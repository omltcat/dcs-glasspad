// GlassPad DX11 instruments. Only consumes public ReShade add-on events.
// ReShade loads this DLL as GlassPad.addon64 in the DX11 host. Rendering stays
// with the host. The add-on observes public view events and copies only the
// textures requested by one local GlassPad worker (reshade33.py).
//
// Lifecycle: start -> viewCreated/bound -> present -> reset/stop.
// Copies run at unbind or present. Present publishes each ready slot independently.
// Aircraft-specific matching, validation and image encoding run in Python.
#define NOMINMAX
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdint>
#include <cstring>
#include <d3d11.h>
#include <mutex>
#include <reshade.hpp>
#include <unordered_map>
#include <utility>
#include <windows.h>
#include <wrl/client.h>

using Microsoft::WRL::ComPtr;
using namespace reshade;
using Clock = std::chrono::steady_clock;
using U = uint32_t;
using Tex = ComPtr<ID3D11Texture2D>;

// ABI v5. Each slot has its own request generation and publication sequence.
// A zero wanted ID disables a slot. Bind zero captures at Present, positive
// values select the nth bind of this view and copy when it is unbound.
static constexpr U side = 4096, stride = side * side * 4, channels = 8, limit = 128;
static constexpr U magic = 0x47503235, base = 16384;
enum Status : U
{
    waiting,
    ready,
    missing,
    unsupported,
    failed
};
struct Candidate
{
    U id, width, height, format, age, samples, firstBind, lastBind, binds, slice, deferred;
    char name[64];
};
struct Slot
{
    volatile U config, wanted, bind;
    volatile LONG seq;
    U applied, id, width, height, status, stamp, copied, dropped;
};
struct Header
{
    U signature, version;
    volatile LONG seq;
    volatile U heartbeat;
    U presented, count, reserved[2];
    Slot slots[channels];
    Candidate list[limit];
};
static_assert(sizeof(Slot) == 48 && sizeof(Candidate) == 108);
static_assert(offsetof(Header, list) == 416 && sizeof(Header) <= base);
static HANDLE mapping;
static Header *out;
static U nextId = 1, frame, order;
static std::mutex gate;
static std::atomic_bool armed{false};
static api::device *owner;
static api::swapchain *primary;
// Borrow the immediate context from the active queue without pinning the device.
static ID3D11DeviceContext *immediate;
struct Entry
{
    Candidate info = {};
    U last = 0, checked = 0, layers = 1;
};
static std::unordered_map<uint64_t, Entry> catalog;

// A slow readback occupies only its own staging resource. Resources are
// created on demand and reused while the source descriptor is unchanged.
struct Copy
{
    Tex staging, resolved;
    U width = 0, height = 0, format = 0;
    bool pending = false, recorded = false;
    Clock::time_point when{};
};
struct Channel
{
    U config = 0, id = 0, bind = 0, format = 0, slice = 0;
    uint64_t view = 0;
    Tex live;
    Copy ring[3];
    Clock::time_point next{};
    U committed = 0;
};
static Channel state[channels];
// Optional one-frame diagnostic. The client reads metadata, not target pixels.
// Only the alpha distribution of static 512x512 shader inputs is sampled.
// There is no swap-chain capture path in this build.
// One opt-in observation, scoped to the two locally identified material sheets.
// The producer never requests a swapchain image or alters the draw.
namespace symbols
{
constexpr U limitDraws = 64, vbytes = 32768, ibytes = 4096;
struct Draw
{
    U role, count, stride, indexSize, vertexBytes, indexBytes, instances, topology;
    BYTE vertices[vbytes], indices[ibytes];
    U sizes[14];
    BYTE vs[14][4096];
    U outputs[8][5];
};
// A discovery request only counts descriptors. Profiles explicitly enable geometry.
struct Profile
{
    U width, height, maxVertices, multiple, indexedOnly, discover;
};
struct Candidate
{
    U width, height, format, indexed, vertices, instances, slot, hits;
};
static Profile profile;
static Candidate candidates[256];
static U candidateCount;
struct Data
{
    U magic, sequence, count, skipped;
    BYTE reference[2][64];
    Draw items[limitDraws];
    // The optional report lives outside the shared ABI v5 catalog.
    alignas(4) BYTE report[3024];
    Profile options;
    U candidateCount;
    Candidate candidates[256];
};
struct CopyPair
{
    ComPtr<ID3D11Buffer> v, i, cb[14];
    U sizes[14];
    U vertexLength, indexLength;
};
static ComPtr<ID3D11RenderTargetView> seen[limitDraws * 8];
static U nseen;
static CopyPair copies[limitDraws];
static Tex matched[2];
static Data *data;
static HANDLE mapping;
static U used, waits;
static bool collecting;
static BYTE signatures[128];
static ULONGLONG retry;
static bool cached()
{
    return data && (matched[0] || matched[1]) && !memcmp(signatures, data->reference, 128);
}
static void forget()
{
    for (auto &s : matched)
        s.Reset();
    retry = 0;
}
static bool ensure(ComPtr<ID3D11Buffer> &dst, const D3D11_BUFFER_DESC &cpu)
{
    if (dst)
    {
        D3D11_BUFFER_DESC old;
        dst->GetDesc(&old);
        if (old.ByteWidth == cpu.ByteWidth)
            return true;
        dst.Reset();
    }
    ComPtr<ID3D11Device> dev;
    immediate->GetDevice(&dev);
    return SUCCEEDED(dev->CreateBuffer(&cpu, nullptr, &dst));
}
static void init()
{
    wchar_t key[80];
    swprintf_s(key, L"Local\\GlassPad-Symbols-v1-%lu", GetCurrentProcessId());
    mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(Data), key);
    if (!mapping)
        return;
    if (GetLastError() != ERROR_ALREADY_EXISTS)
        data = static_cast<Data *>(MapViewOfFile(mapping, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(Data)));
    if (!data)
    {
        CloseHandle(mapping);
        mapping = nullptr;
        return;
    }
    data->magic = 0x39525752;
}
static void clear()
{

    while (nseen)
        seen[--nseen].Reset();
    used = waits = 0;
    collecting = false;
}
static void close()
{
    clear();
    forget();
    for (auto &p : copies)
        p = {};
    if (data)
    {
        UnmapViewOfFile(data);
        data = nullptr;
    }
    if (mapping)
    {
        CloseHandle(mapping);
        mapping = nullptr;
    }
}
static void classify(const Tex &source, const U *sums)
{
    if (!data)
        return;
    for (U role = 0; role < 2; role++)
    {
        U diff = 0, flip = 0, weight = 0;
        for (U k = 0; k < 64; k++)
        {
            const int a = int(sums[k] / 1024);
            weight += a;
            diff += abs(a - int(signatures[role * 64 + k]));
            flip += abs(a - int(signatures[role * 64 + (k ^ 56)]));
        }
        if (weight > 128 && (std::min)(diff, flip) <= 96)
            matched[role] = source;
    }
}
// Copy a bounded buffer range before DCS reuses its dynamic geometry.
static bool stage(ID3D11Buffer *src, U offset, U bytes, ComPtr<ID3D11Buffer> &dst)
{
    D3D11_BUFFER_DESC d = {};
    src->GetDesc(&d);
    if (!bytes || offset > d.ByteWidth || bytes > d.ByteWidth - offset)
        return false;
    ComPtr<ID3D11Device> dev;
    immediate->GetDevice(&dev);
    D3D11_BUFFER_DESC cpu = {};
    cpu.ByteWidth = bytes;
    cpu.Usage = D3D11_USAGE_STAGING;
    cpu.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    if (!ensure(dst, cpu))
        return false;
    D3D11_BOX range = {offset, 0, 0, offset + bytes, 1, 1};
    immediate->CopySubresourceRegion(dst.Get(), 0, 0, 0, 0, src, 0, &range);
    return true;
}
static void capture(U role, U n, U instances, U first, int32_t baseVertex, bool indexed)
{
    if (!n || n > 2048 || used >= limitDraws)
    {
        data->skipped++;
        return;
    }
    ComPtr<ID3D11Buffer> vb, ib;
    U stride = 0, vo = 0, io = 0, is = 0;
    immediate->IAGetVertexBuffers(0, 1, &vb, &stride, &vo);
    if (!vb || !stride || stride > 256)
    {
        data->skipped++;
        return;
    }
    if (indexed)
    {
        DXGI_FORMAT fmt;
        immediate->IAGetIndexBuffer(&ib, &fmt, &io);
        is = fmt == DXGI_FORMAT_R16_UINT ? 2 : fmt == DXGI_FORMAT_R32_UINT ? 4 : 0;
        if (!ib || !is || n * is > ibytes || uint64_t(first) * is + io > UINT32_MAX)
        {
            data->skipped++;
            return;
        }
    }
    D3D11_BUFFER_DESC d;
    vb->GetDesc(&d);
    const int64_t start = vo + (indexed ? int64_t(baseVertex) : int64_t(first)) * stride;
    if (start < 0 || start >= d.ByteWidth)
    {
        data->skipped++;
        return;
    }
    U length = (std::min)(U(d.ByteWidth - start), (std::min)(n * stride, vbytes));
    length -= length % stride;
    CopyPair &copy = copies[used];
    if (!stage(vb.Get(), U(start), length, copy.v) || (indexed && !stage(ib.Get(), io + first * is, n * is, copy.i)))
    {
        copy = {};
        data->skipped++;
        return;
    }
    D3D11_PRIMITIVE_TOPOLOGY topology;
    immediate->IAGetPrimitiveTopology(&topology);
    Draw &draw = data->items[used++];
    draw.role = role;
    draw.stride = stride;
    draw.indexSize = is;
    draw.count = n;
    draw.instances = instances;
    draw.vertexBytes = copy.vertexLength = length;
    draw.indexBytes = copy.indexLength = n * is;
    draw.topology = U(topology);
    // Snapshot the per-draw VS constants before the next label reuses them.
    // Copy whole constant buffers; partial copies are invalid on DX11.0.
    ID3D11Buffer *slots[14] = {};
    immediate->VSGetConstantBuffers(0, 1, slots);
    ComPtr<ID3D11Device> dev;
    immediate->GetDevice(&dev);
    for (U j = 0; j < 1; j++)
    {
        draw.sizes[j] = copy.sizes[j] = 0;
        ComPtr<ID3D11Buffer> src;
        src.Attach(slots[j]);
        if (!src)
            continue;
        D3D11_BUFFER_DESC desc = {};
        src->GetDesc(&desc);
        if (!desc.ByteWidth || desc.ByteWidth > 65536)
            continue;
        D3D11_BUFFER_DESC cpu = {};
        cpu.ByteWidth = desc.ByteWidth;
        cpu.Usage = D3D11_USAGE_STAGING;
        cpu.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        if (!ensure(copy.cb[j], cpu))
            continue;
        immediate->CopyResource(copy.cb[j].Get(), src.Get());
        copy.sizes[j] = (std::min)(desc.ByteWidth, 128u);
    }
}
static bool pull(ComPtr<ID3D11Buffer> &buffer, BYTE *out, U size)
{
    if (!size || !buffer)
        return true;
    D3D11_MAPPED_SUBRESOURCE map = {};
    if (FAILED(immediate->Map(buffer.Get(), 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &map)))
        return false;
    memcpy(out, map.pData, size);
    immediate->Unmap(buffer.Get(), 0);

    return true;
}
static bool finish(U req)
{
    if (!data)
        return true;
    if (!waits++)
    {
        data->count = data->skipped = 0;
        if (matched[0] || matched[1])
        {
            collecting = true;
            return false;
        }
    }
    collecting = false;
    for (U i = 0; i < used; i++)
    {
        auto &d = data->items[i];
        for (U j = 0; j < 1; j++)
        {
            const U n = copies[i].sizes[j];
            if (!pull(copies[i].cb[j], d.vs[j], n))
            {
                if (waits < 6)
                    return false;
                d.sizes[j] = 0;
            }
            else
                d.sizes[j] = n;
        }
        if (!pull(copies[i].v, d.vertices, copies[i].vertexLength) || !pull(copies[i].i, d.indices, copies[i].indexLength))
        {
            if (waits < 6)
                return false;
            d.vertexBytes = d.indexBytes = 0;
            data->skipped++;
        }
    }
    // A missing draw may indicate a new mission, or an off-axis cockpit.
    if (!used && cached())
    {
        forget();
        retry = GetTickCount64() + 3000;
    }
    data->count = used;
    data->sequence = req;
    return true;
}
} // namespace symbols

namespace trace
{
constexpr U tag = 0x35525752, capacity = 30;
struct Row
{
    U input, format, target, bind, width, height, outputFormat, draws, slot;
    BYTE alpha[64];
};
struct Report
{
    U magic, rows, draws, dropped, pending, ignored;
    Row row[capacity];
};
static_assert(sizeof(Report) == sizeof(symbols::Data::report));
struct Sample
{
    Tex original, cpu;
    U fmt = 0;
};
static Report report;
static Sample samples[capacity];
static U count = 0, request = 0, passes = 0;
static std::atomic_bool active{false};
static Report *shared()
{
    return reinterpret_cast<Report *>(symbols::data->report);
}
static void clear()
{
    active = false;
    symbols::clear();
    for (U i = 0; i < count; i++)
        samples[i] = {};
    count = request = passes = 0;
    report = {};
}
static bool rgba(U f)
{
    return (f >= 27 && f <= 29) || f == 87 || f == 90 || f == 91;
}

// A view ID names the destination, not the static symbol sheet. Query it
// at the draw rather than guessing from the order of previous bindings.
static void observe(api::command_list *cmd, U nverts, U inst, U first, int32_t baseVertex, bool isIndexed)
{
    if (!active || cmd->get_device() != owner || cmd->get_native() != uint64_t(immediate))
        return;
    if (symbols::profile.discover != 1 && ((symbols::profile.indexedOnly && !isIndexed) || inst != 1 ||
                                       nverts > symbols::profile.maxVertices || nverts % symbols::profile.multiple))
        return;
    if (++report.draws > 40000)
    {
        ++report.dropped;
        active = false;
        return;
    }
    ID3D11ShaderResourceView *views[16] = {};
    immediate->PSGetShaderResources(0, 16, views);
    bool copied = false;
    for (U slot = 0; slot < 16; slot++)
    {
        if (!views[slot])
            continue;
        ComPtr<ID3D11Resource> resource;
        views[slot]->GetResource(&resource);
        views[slot]->Release();
        D3D11_RESOURCE_DIMENSION dim;
        resource->GetType(&dim);
        if (dim != D3D11_RESOURCE_DIMENSION_TEXTURE2D)
            continue;
        auto *texture = static_cast<ID3D11Texture2D *>(resource.Get());
        if (symbols::collecting)
        {
            for (U role = 0; role < 2; role++)
                if (!copied && texture == symbols::matched[role].Get())
                {
                    symbols::capture(role, nverts, inst, first, baseVertex, isIndexed);
                    copied = true;
                }
            continue;
        }
        D3D11_TEXTURE2D_DESC d;
        texture->GetDesc(&d);
        if (symbols::profile.discover)
        {
            // Narrow discovery before the descriptor table fills with scenery.
            using namespace symbols;
            if (profile.discover == 2 && (d.Width != profile.width || d.Height != profile.height))
                continue;
            symbols::Candidate key{d.Width, d.Height, U(d.Format), U(isIndexed), nverts, inst, slot, 1};
            U i = 0;
            while (i < candidateCount && memcmp(&candidates[i], &key, offsetof(symbols::Candidate, hits)))
                ++i;
            if (i < candidateCount)
                ++candidates[i].hits;
            else if (i < 256)
                candidates[candidateCount++] = key;
            else
                ++report.dropped;
            continue;
        }
        if (d.Width != symbols::profile.width || d.Height != symbols::profile.height || d.ArraySize != 1 ||
            d.SampleDesc.Count != 1 ||
            (d.BindFlags & (D3D11_BIND_RENDER_TARGET | D3D11_BIND_DEPTH_STENCIL | D3D11_BIND_UNORDERED_ACCESS)))
            continue;
        if (!rgba(d.Format))
        {
            ++report.ignored;
            continue;
        }
        U n = 0;
        while (n < count && samples[n].original.Get() != texture)
            ++n;
        if (n == count)
        {
            if (count == capacity)
            {
                ++report.dropped;
                continue;
            }
            samples[n].original = texture;
            samples[n].fmt = d.Format;
            ++count;
        }
        ComPtr<ID3D11RenderTargetView> target;
        immediate->OMGetRenderTargets(1, &target, nullptr);
        if (!target)
            continue;
        U id = 0, bind = 0;
        {
            std::lock_guard lock(gate);
            auto it = catalog.find(reinterpret_cast<uint64_t>(target.Get()));
            if (it != catalog.end())
            {
                id = it->second.info.id;
                bind = it->second.info.binds;
            }
        }
        ComPtr<ID3D11Resource> output;
        target->GetResource(&output);
        output->GetType(&dim);
        if (dim != D3D11_RESOURCE_DIMENSION_TEXTURE2D)
            continue;
        static_cast<ID3D11Texture2D *>(output.Get())->GetDesc(&d);
        U j = 0;
        for (; j < report.rows; j++)
        {
            Row &r = report.row[j];
            if (r.input == n && r.target == id && r.bind == bind && r.width == d.Width && r.height == d.Height &&
                r.outputFormat == d.Format)
            {
                ++r.draws;
                break;
            }
        }
        if (j < report.rows)
            continue;
        if (report.rows == capacity)
        {
            ++report.dropped;
            continue;
        }
        report.row[report.rows++] = {n, samples[n].fmt, id, bind, d.Width, d.Height, U(d.Format), 1, slot, {}};
    }
}
static bool draw(api::command_list *cmd, U n, U inst, U first, U)
{
    observe(cmd, n, inst, first, 0, false);
    return false;
}
static bool indexed(api::command_list *cmd, U n, U inst, U first, int32_t offset, U)
{
    observe(cmd, n, inst, first, offset, true);
    return false;
}

static void tick()
{
    if (!symbols::data)
        return;
    auto *result = shared();
    result->magic = tag;
    auto *control = reinterpret_cast<volatile LONG *>(out->reserved);
    const U req = control[0];
    if (!req || req == U(control[1]))
    {
        if (request)
            clear();
        return;
    }
    if (request != req)
    {
        clear();
        request = req;
        auto &p = symbols::profile;
        auto next = symbols::data->options;
        if (memcmp(&next, &p, sizeof(p)) || memcmp(symbols::signatures, symbols::data->reference, 128))
            symbols::forget();
        p = next;
        p.multiple = std::max(1u, p.multiple);
        p.maxVertices = std::min(2048u, p.maxVertices);
        symbols::candidateCount = symbols::data->candidateCount = 0;
        symbols::data->count = symbols::data->skipped = 0;
        if (p.discover)
        {
            active = true;
            return;
        }
        if (symbols::cached())
        {
            symbols::collecting = true;
            symbols::waits = 1;
            passes = 1;
        }
        else if (symbols::data)
        {
            if (GetTickCount64() < symbols::retry)
            {
                symbols::data->count = 0;
                symbols::data->sequence = req;
                *result = report;
                result->magic = tag;
                InterlockedExchange(control + 1, LONG(request));
                clear();
                return;
            }
            symbols::forget();
            symbols::retry = GetTickCount64() + 4000;
            memcpy(symbols::signatures, symbols::data->reference, 128);
        }
        active = true;
        return;
    }
    active = false;
    if (symbols::profile.discover)
    {
        symbols::data->candidateCount = symbols::candidateCount;
        memcpy(symbols::data->candidates, symbols::candidates, symbols::candidateCount * sizeof(symbols::Candidate));
        symbols::data->sequence = req;
        *result = report;
        result->magic = tag;
        InterlockedExchange(control + 1, LONG(req));
        clear();
        return;
    }
    if (++passes == 1)
    {
        ComPtr<ID3D11Device> dev;
        immediate->GetDevice(&dev);
        for (U i = 0; i < count; i++)
        {
            Sample &s = samples[i];
            D3D11_TEXTURE2D_DESC d = {};
            d.Width = symbols::profile.width;
            d.Height = symbols::profile.height;
            d.MipLevels = d.ArraySize = d.SampleDesc.Count = 1;
            d.Format = DXGI_FORMAT(s.fmt);
            d.Usage = D3D11_USAGE_STAGING;
            d.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
            if (FAILED(dev->CreateTexture2D(&d, nullptr, &s.cpu)))
            {
                ++report.dropped;
                continue;
            }
            immediate->CopySubresourceRegion(s.cpu.Get(), 0, 0, 0, 0, s.original.Get(), 0, nullptr);

            ++report.pending;
        }
    }
    else
    {
        for (U i = 0; i < count; i++)
        {
            Sample &s = samples[i];
            if (!s.cpu)
                continue;
            D3D11_MAPPED_SUBRESOURCE map = {};
            if (FAILED(immediate->Map(s.cpu.Get(), 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &map)))
                continue;
            U sums[64] = {};
            for (U y = 0; y < 512; y += 2)
            {
                auto *line = static_cast<BYTE *>(map.pData) + (y * symbols::profile.height / 512) * map.RowPitch;
                for (U x = 0; x < 512; x += 2)
                    sums[(y / 64) * 8 + x / 64] += line[(x * symbols::profile.width / 512) * 4 + 3];
            }
            immediate->Unmap(s.cpu.Get(), 0);
            symbols::classify(s.original, sums);
            for (U j = 0; j < report.rows; j++)
                if (report.row[j].input == i)
                    for (U k = 0; k < 64; k++)
                        report.row[j].alpha[k] = BYTE(sums[k] / 1024);
            s.cpu.Reset();
            --report.pending;
        }
    }
    if (!report.pending || passes > 20)
    {
        if (!symbols::finish(request))
        {
            active = symbols::collecting;
            return;
        }
        report.magic = tag;
        *result = report;
        InterlockedExchange(control + 1, LONG(request));
        clear();
    }
}
} // namespace trace

// Workers own their recording state. Only ExecuteCommandList transfers
// staging references to the immediate thread. Never Map a deferred context.
struct Recording
{
    Channel slots[channels];
};
static std::mutex recordingsGate;
static std::atomic_bool hasRequests{false};
static std::unordered_map<api::command_list *, Recording> recordings;
struct Selection
{
    U id, config, bind;
    Clock::time_point next;
};
static Selection wanted[channels];

static void discardRecording(api::command_list *cmd)
{
    std::lock_guard lock(recordingsGate);
    recordings.erase(cmd);
}

// Create a session-local map for this process and first DX11 device only.
// Reject collisions so an existing mapping cannot supply an unexpected layout.
static void start(api::device *device)
{
    if (device->get_api() != api::device_api::d3d11 || owner)
        return;
    wchar_t key[80];
    swprintf_s(key, L"Local\\GlassPad-DX11-v5-%lu", GetCurrentProcessId());
    mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE | SEC_RESERVE, 0,
                                 base + channels * stride, key);
    if (!mapping)
        return;
    if (GetLastError() == ERROR_ALREADY_EXISTS)
    {
        CloseHandle(mapping);
        mapping = nullptr;
        return;
    }
    out = (Header *)MapViewOfFile(mapping, FILE_MAP_ALL_ACCESS, 0, 0, base + channels * stride);
    if (!out)
    {
        CloseHandle(mapping);
        mapping = nullptr;
        return;
    }
    if (!VirtualAlloc(out, base, MEM_COMMIT, PAGE_READWRITE))
    {
        UnmapViewOfFile(out);
        out = nullptr;
        CloseHandle(mapping);
        return;
    }
    symbols::init();
    out->version = 5;
    owner = device;
    frame = 0;
    order = 0;
    out->signature = magic;
}

// Retire pending work on swapchain loss or heartbeat expiry. Keep the map
// open so a later reader can request a new selection on the same device.
static void reset(api::swapchain *chain, bool)
{
    if (chain != primary)
        return;
    trace::clear();
    symbols::forget();
    armed = false;
    hasRequests = false;
    {
        std::lock_guard lock(recordingsGate);
        recordings.clear();
        for (auto &request : wanted)
            request = {};
    }
    primary = nullptr;
    if (!out)
        return;
    InterlockedIncrement(&out->seq);
    out->count = 0;
    InterlockedIncrement(&out->seq);
    for (U i = 0; i < channels; ++i)
    {
        auto &slot = out->slots[i];
        InterlockedIncrement(&slot.seq);
        state[i] = {};
        slot.applied = slot.stamp = 0;
        slot.status = waiting;
        InterlockedIncrement(&slot.seq);
    }
    std::lock_guard lock(gate);
    for (auto &[_, e] : catalog)
        e.last = 0;
    order = 0;
}

static void stop(api::device *device)
{
    if (device != owner)
        return;
    reset(primary, false);
    symbols::close();
    out->signature = 0;
    owner = nullptr;
    immediate = nullptr;
    catalog.clear();
    UnmapViewOfFile(out);
    out = nullptr;
    CloseHandle(mapping);
    mapping = nullptr;
}

// Keep this allowlist in step with convert() below.
static bool supported(DXGI_FORMAT f)
{
    switch (f)
    {
    case DXGI_FORMAT_R8_UNORM:
    case DXGI_FORMAT_R8G8_UNORM:
    case DXGI_FORMAT_R8G8_UINT:
    case DXGI_FORMAT_R16_FLOAT:
    case DXGI_FORMAT_R16G16_FLOAT:
    case DXGI_FORMAT_R16G16_UNORM:
    case DXGI_FORMAT_R32_FLOAT:
    case DXGI_FORMAT_R16G16B16A16_FLOAT:
    case DXGI_FORMAT_R8G8B8A8_TYPELESS:
    case DXGI_FORMAT_R8G8B8A8_UNORM:
    case DXGI_FORMAT_R8G8B8A8_UNORM_SRGB:
    case DXGI_FORMAT_B8G8R8A8_TYPELESS:
    case DXGI_FORMAT_B8G8R8A8_UNORM:
    case DXGI_FORMAT_B8G8R8A8_UNORM_SRGB:
    case DXGI_FORMAT_B8G8R8X8_UNORM:
    case DXGI_FORMAT_B8G8R8X8_TYPELESS:
    case DXGI_FORMAT_B8G8R8X8_UNORM_SRGB:
    case DXGI_FORMAT_R10G10B10A2_UNORM:
    case DXGI_FORMAT_R11G11B10_FLOAT:
        return true;
    default:
        return false;
    }
}

// Read the optional DX11 debug label. A missing label is valid input.
static void identify(Entry &e, ID3D11Resource *r)
{
    UINT len = sizeof(e.info.name) - 1;
    if (SUCCEEDED(r->GetPrivateData(WKPDID_D3DDebugObjectName, &len, e.info.name)))
        e.info.name[len] = 0;
    else
        e.info.name[0] = 0;
}

// Record eligible render-target views without copying pixels. For MSAA
// the view can specify the typed format required to resolve a typeless resource.
static void viewCreated(api::device *dev, api::resource res, api::resource_usage usage,
                        const api::resource_view_desc &desc, api::resource_view view)
{
    if (dev != owner || usage != api::resource_usage::render_target || !res.handle || !view.handle)
        return;
    auto *raw = reinterpret_cast<ID3D11Resource *>(res.handle);
    D3D11_RESOURCE_DIMENSION dim;
    raw->GetType(&dim);
    if (dim != D3D11_RESOURCE_DIMENSION_TEXTURE2D)
        return;
    auto *texture = static_cast<ID3D11Texture2D *>(raw);
    D3D11_TEXTURE2D_DESC d;
    texture->GetDesc(&d);
    if (d.Width < 16 || d.Height < 16 || d.Width > side || d.Height > side ||
        !(d.BindFlags & D3D11_BIND_RENDER_TARGET) || d.SampleDesc.Count > 16 || desc.texture.first_level != 0)
        return;
    Entry e;
    e.info.samples = d.SampleDesc.Count;
    e.info.format = d.Format;
    D3D11_RENDER_TARGET_VIEW_DESC actual = {};
    reinterpret_cast<ID3D11RenderTargetView *>(view.handle)->GetDesc(&actual);
    if (actual.ViewDimension == D3D11_RTV_DIMENSION_TEXTURE2DARRAY)
    {
        e.info.slice = actual.Texture2DArray.FirstArraySlice;
        e.layers = actual.Texture2DArray.ArraySize;
    }
    else if (actual.ViewDimension == D3D11_RTV_DIMENSION_TEXTURE2DMSARRAY)
    {
        e.info.slice = actual.Texture2DMSArray.FirstArraySlice;
        e.layers = actual.Texture2DMSArray.ArraySize;
    }
    if (!e.layers || e.layers > d.ArraySize || e.info.slice > d.ArraySize - e.layers)
        return;
    if (e.info.samples > 1 && actual.Format != DXGI_FORMAT_UNKNOWN)
        e.info.format = actual.Format;
    e.info.width = d.Width;
    e.info.height = d.Height;
    identify(e, raw);
    std::lock_guard lock(gate);
    e.info.id = nextId;
    nextId += e.layers;
    catalog.emplace(view.handle, std::move(e));
}

// IDs are never recycled when a render-target handle is reused.
static void viewGone(api::device *dev, api::resource_view view)
{
    if (dev != owner)
        return;
    std::lock_guard lock(gate);
    catalog.erase(view.handle);
}

// Convert padded GPU rows once, before crossing the process boundary.
// Float formats use the same clipped [0,1] intensity range as the PNG path.
static BYTE intensity(U bits, U mantissa)
{
    const U exponent = bits >> mantissa;
    const U fraction = bits & ((1u << mantissa) - 1);
    if (exponent == 31 && fraction)
        return 0; // NaN
    if (exponent >= 15)
        return 255;
    if (!exponent)
        return 0;
    const U shift = 15 - exponent + mantissa;
    return BYTE((((1u << mantissa) + fraction) * 255 + (1u << (shift - 1))) >> shift);
}

static void convert(BYTE *dst, const D3D11_MAPPED_SUBRESOURCE &map, const Copy &copy)
{
    for (U y = 0; y < copy.height; ++y, dst += copy.width * 4)
    {
        const auto src = static_cast<const BYTE *>(map.pData) + y * map.RowPitch;
        if (copy.format >= DXGI_FORMAT_B8G8R8A8_UNORM) // BGRA/BGRX, the PNG encoder ignores alpha.
        {
            memcpy(dst, src, copy.width * 4);
            continue;
        }
        for (U x = 0; x < copy.width; ++x)
        {
            BYTE *p = dst + 4 * x;
            // Decode one/two-component views before any 32-bit loads.
            // A scalar is represented as gray, never classified by green.
            p[3] = 255;
            auto halfByte = [](uint16_t h) -> BYTE { return (h & 0x8000) ? 0 : intensity(h, 10); };
            switch (copy.format)
            {
            case DXGI_FORMAT_R8_UNORM:
                p[0] = p[1] = p[2] = src[x];
                continue;
            case DXGI_FORMAT_R8G8_UNORM:
            case DXGI_FORMAT_R8G8_UINT:
                p[0] = 0;
                p[1] = src[x * 2 + 1];
                p[2] = src[x * 2];
                continue;
            case DXGI_FORMAT_R16_FLOAT:
                p[0] = p[1] = p[2] = halfByte(reinterpret_cast<const uint16_t *>(src)[x]);
                continue;
            case DXGI_FORMAT_R16G16_UNORM:
            case DXGI_FORMAT_R16G16_FLOAT: {
                const auto q = reinterpret_cast<const uint16_t *>(src) + 2 * x;
                p[0] = 0;
                for (U i = 0; i < 2; i++)
                    p[2 - i] = copy.format == DXGI_FORMAT_R16G16_FLOAT ? halfByte(q[i]) : BYTE((U(q[i]) + 128u) / 257u);
                continue;
            }
            case DXGI_FORMAT_R32_FLOAT: {
                const float f = reinterpret_cast<const float *>(src)[x];
                p[0] = p[1] = p[2] = f >= 1 ? 255 : f > 0 ? BYTE(f * 255 + .5f) : 0;
                continue;
            }
            }
            const U v = reinterpret_cast<const U *>(src)[x];
            if (copy.format == DXGI_FORMAT_R16G16B16A16_FLOAT)
            {
                const auto half = reinterpret_cast<const uint16_t *>(src) + 4 * x;
                for (U i = 0; i < 3; ++i)
                    p[2 - i] = (half[i] & 0x8000) ? 0 : intensity(half[i], 10);
            }
            else if (copy.format == DXGI_FORMAT_R11G11B10_FLOAT)
            {
                p[0] = intensity(v >> 22, 5);
                p[1] = intensity((v >> 11) & 2047, 6);
                p[2] = intensity(v & 2047, 6);
            }
            else if (copy.format == DXGI_FORMAT_R10G10B10A2_UNORM)
            {
                for (U i = 0; i < 3; ++i)
                    p[2 - i] = BYTE((((v >> (10 * i)) & 1023) * 255 + 511) / 1023);
            }
            else
            {
                p[0] = BYTE(v >> 16);
                p[1] = BYTE(v >> 8);
                p[2] = BYTE(v);
            }
        }
    }
}

// Record resolve and copy on the context that owns the source pass.
static bool produce(Channel &ch, Copy &copy, ID3D11DeviceContext *ctx)
{
    D3D11_TEXTURE2D_DESC d{};
    ch.live->GetDesc(&d);
    const bool msaa = d.SampleDesc.Count > 1;
    const auto fmt = DXGI_FORMAT(ch.format);
    if (!supported(fmt) || d.Width > side || d.Height > side || ch.slice >= d.ArraySize)
        return false;
    // A recorded list may be replayed. Never recycle its staging texture
    // as a destination for a subsequent immediate-context copy.
    if (copy.recorded)
        copy = {};
    if (!copy.staging || copy.width != d.Width || copy.height != d.Height || copy.format != ch.format ||
        msaa != bool(copy.resolved.Get()))
    {
        ComPtr<ID3D11Device> dev;
        ctx->GetDevice(&dev);
        D3D11_TEXTURE2D_DESC desc{};
        desc.Width = d.Width;
        desc.Height = d.Height;
        desc.Format = fmt;
        desc.MipLevels = desc.ArraySize = desc.SampleDesc.Count = 1;
        Tex resolve, staging;
        if (msaa)
        {
            UINT support = 0;
            if (FAILED(dev->CheckFormatSupport(fmt, &support)) ||
                !(support & D3D11_FORMAT_SUPPORT_MULTISAMPLE_RESOLVE) ||
                FAILED(dev->CreateTexture2D(&desc, nullptr, &resolve)))
                return false;
        }
        desc.Usage = D3D11_USAGE_STAGING;
        desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
        if (FAILED(dev->CreateTexture2D(&desc, nullptr, &staging)))
            return false;
        copy.staging.Swap(staging);
        copy.resolved.Swap(resolve);
        copy.width = desc.Width;
        copy.height = desc.Height;
        copy.format = ch.format;
    }
    U sub = D3D11CalcSubresource(0, ch.slice, d.MipLevels);
    auto *texture = ch.live.Get();
    if (msaa)
    {
        ctx->ResolveSubresource(copy.resolved.Get(), 0, texture, sub, fmt);
        sub = 0;
        texture = copy.resolved.Get();
    }
    ctx->CopySubresourceRegion(copy.staging.Get(), 0, 0, 0, 0, texture, sub, nullptr);
    copy.when = Clock::now();
    copy.pending = true;
    return true;
}

static void enqueue(U index)
{
    auto &ch = state[index];
    auto &slot = out->slots[index];
    if (Clock::now() >= ch.next)
    {
        Copy *free = nullptr;
        for (auto &copy : ch.ring)
            if (!copy.pending)
            {
                free = &copy;
                break;
            }
        if (!free || !produce(ch, *free, immediate))
        {
            ++slot.dropped;
            if (free)
                slot.status = failed;
        }
        else
            ch.next = free->when + std::chrono::microseconds(22222);
    }
    ch.live.Reset();
    ch.view = 0;
}

// Finish the requested occurrence before a later pass reuses its texture.
// A command list can be discarded or replayed, so keep its own staging copy.
static void flushWorker(Recording &work, ID3D11DeviceContext *ctx, U count, const api::resource_view *views,
                        bool closing)
{
    for (auto &ch : work.slots)
    {
        if (!ch.live || (!closing && !ch.bind))
            continue;
        bool retained = false;
        for (U j = 0; views && j < count; ++j)
            retained |= views[j].handle == ch.view;
        if (!retained)
        {
            produce(ch, ch.ring[0], ctx);
            ch.live.Reset();
        }
    }
}

static void closing(api::command_list *cmd)
{
    if (!armed || cmd->get_device() != owner)
        return;
    std::lock_guard lock(recordingsGate);
    auto it = recordings.find(cmd);
    if (it != recordings.end())
        flushWorker(it->second, reinterpret_cast<ID3D11DeviceContext *>(cmd->get_native()), 0, nullptr, true);
}

// ReShade DX11 reports (finished list, recorder) after FinishCommandList,
// then (immediate context, finished list) before ExecuteCommandList.
static void secondary(api::command_list *dst, api::command_list *src)
{
    if (!armed || dst->get_device() != owner)
        return;
    std::lock_guard lock(recordingsGate);
    auto it = recordings.find(src);
    if (it == recordings.end())
        return;
    if (!armed)
        return;
    if (dst->get_native() != uint64_t(immediate))
    {
        auto work = std::move(it->second);
        recordings.erase(it);
        recordings.insert_or_assign(dst, std::move(work));
        return;
    }
    for (U i = 0; i < channels; ++i)
    {
        const auto &recorded = it->second.slots[i];
        auto &ch = state[i];
        if (!recorded.ring[0].pending || recorded.config != ch.config || recorded.id != ch.id || Clock::now() < ch.next)
            continue;
        for (auto &copy : ch.ring)
        {
            if (copy.pending)
                continue;
            copy = recorded.ring[0];
            copy.recorded = true;
            copy.when = Clock::now();
            ch.next = copy.when + std::chrono::microseconds(22222);
            break;
        }
    }
}

// Bind order is per frame, bind count is per view. A requested occurrence
// can be copied before a later pass overwrites the same pooled texture.
static void bound(api::command_list *cmd, U count, const api::resource_view *views, api::resource_view)
{
    if (!armed || cmd->get_device() != owner)
        return;
    auto *ctx = reinterpret_cast<ID3D11DeviceContext *>(cmd->get_native());
    const bool worker = ctx->GetType() == D3D11_DEVICE_CONTEXT_DEFERRED;
    std::unique_lock workerLock(recordingsGate, std::defer_lock);
    if (worker && hasRequests)
    {
        workerLock.lock();
        if (!armed)
            return;
        auto it = recordings.find(cmd);
        if (it != recordings.end())
            flushWorker(it->second, ctx, count, views, false);
    }
    for (U i = 0; !worker && i < channels; ++i)
    {
        auto &ch = state[i];
        if (!ch.live || !ch.bind)
            continue;
        bool retained = false;
        for (U j = 0; views && j < count; ++j)
            retained |= views[j].handle == ch.view;
        if (!retained)
            enqueue(i);
    }
    for (U j = 0; views && j < count; ++j)
    {
        const auto handle = views[j].handle;
        Candidate info;
        U layers;
        bool inspect = false;
        {
            std::lock_guard lock(gate);
            auto it = catalog.find(handle);
            if (it == catalog.end())
                continue;
            auto &entry = it->second;
            if (entry.last != frame + 1)
            {
                entry.last = frame + 1;
                entry.info.firstBind = order + 1;
                entry.info.binds = 0;
            }
            entry.info.lastBind = ++order;
            ++entry.info.binds;
            // Some hosts set their debug label after creating the view.
            if (!entry.info.name[0] && (!entry.checked || frame + 1 - entry.checked >= 120))
            {
                inspect = true;
                entry.checked = frame + 1;
            }
            layers = entry.layers;
            entry.info.deferred = worker;
            info = entry.info;
        }
        if (inspect)
        {
            ComPtr<ID3D11Resource> resource;
            reinterpret_cast<ID3D11RenderTargetView *>(handle)->GetResource(&resource);
            if (resource)
            {
                Entry label;
                identify(label, resource.Get());
                std::lock_guard lock(gate);
                auto it = catalog.find(handle);
                if (it != catalog.end() && it->second.info.id == info.id)
                    memcpy(it->second.info.name, label.info.name, sizeof(label.info.name));
            }
        }
        if (worker && !workerLock.owns_lock())
            continue;
        for (U i = 0; i < channels; ++i)
        {
            const U id = worker ? wanted[i].id : state[i].id;
            const U bind = worker ? wanted[i].bind : state[i].bind;
            if (!id || id - info.id >= layers || (bind && bind != info.binds))
                continue;
            if (worker && Clock::now() < wanted[i].next)
                continue;
            auto &ch = worker ? recordings[cmd].slots[i] : state[i];
            if (ch.live || (worker && ch.ring[0].pending))
                continue;
            if (worker)
            {
                ch.config = wanted[i].config;
                ch.id = id;
                ch.bind = bind;
            }
            ch.slice = info.slice + (id - info.id);
            auto *view = reinterpret_cast<ID3D11RenderTargetView *>(handle);
            ComPtr<ID3D11Resource> resource;
            view->GetResource(&resource);
            if (resource && SUCCEEDED(resource.As(&ch.live)))
            {
                ch.view = handle;
                ch.format = info.format;
            }
        }
    }
}

// Present publishes only the newest ready copy. Never block on a busy GPU
// or invalidate peer slots when one instrument stops drawing.
static void consume(U index)
{
    auto &ch = state[index];
    auto &slot = out->slots[index];
    Copy *readyCopy = nullptr;
    D3D11_MAPPED_SUBRESOURCE map{};
    for (auto &copy : ch.ring)
    {
        if (!copy.pending || (readyCopy && copy.when <= readyCopy->when))
            continue;
        if (Clock::now() - copy.when > std::chrono::milliseconds(250))
        {
            copy.pending = false;
            ++slot.dropped;
            continue;
        }
        D3D11_MAPPED_SUBRESOURCE candidate{};
        auto hr = immediate->Map(copy.staging.Get(), 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &candidate);
        if (hr == DXGI_ERROR_WAS_STILL_DRAWING)
            continue;
        if (FAILED(hr))
        {
            copy.pending = false;
            ++slot.dropped;
            continue;
        }
        if (readyCopy)
            immediate->Unmap(readyCopy->staging.Get(), 0);
        map = candidate;
        readyCopy = &copy;
    }
    if (!readyCopy)
        return;
    auto &copy = *readyCopy;
    auto dst = reinterpret_cast<BYTE *>(out) + base + index * stride;
    const U bytes = copy.width * copy.height * 4;
    // Reserve address space for eight maximum-size views but only commit
    // the real BGRA footprint of each selected instrument.
    if (bytes <= ch.committed || VirtualAlloc(dst, bytes, MEM_COMMIT, PAGE_READWRITE))
    {
        ch.committed = (std::max)(bytes, ch.committed);
        convert(dst, map, copy);
        slot.width = copy.width;
        slot.height = copy.height;
        slot.stamp = GetTickCount();
        slot.status = ready;
        ++slot.copied;
    }
    else
        slot.status = failed;
    immediate->Unmap(copy.staging.Get(), 0);
    for (auto &old : ch.ring)
        if (old.pending && old.when <= copy.when)
            old.pending = false;
}

static void present(api::command_queue *q, api::swapchain *chain, const api::rect *, const api::rect *, U,
                    const api::rect *)
{
    if (!out || !chain || q->get_device() != owner || (primary && primary != chain))
        return;
    if (!out->heartbeat || GetTickCount() - out->heartbeat > 1500)
    {
        if (armed)
            reset(primary, false);
        return;
    }
    if (!armed)
        immediate = reinterpret_cast<ID3D11DeviceContext *>(q->get_native());
    armed = true;
    primary = chain;
    trace::tick();
    // Keep the catalog write short. Pixel conversion uses separate slot locks.
    InterlockedIncrement(&out->seq);
    ++out->presented;
    {
        std::lock_guard lock(gate);
        ++frame;
        order = 0;
        // Prioritize selected and currently bound views over inactive ones
        // when a scene contains more candidates than fit in the catalog.
        U n = 0;
        for (U pass = 0; pass < 3 && n < limit; ++pass)
        {
            for (auto &[_, e] : catalog)
            {
                if (!e.last || n == limit)
                    continue;
                // Each exposed slice gets a stable ID. A selected static view
                // survives long gaps until the host destroys its RTV.
                for (U layer = 0; layer < e.layers && n < limit; ++layer)
                {
                    Candidate row = e.info;
                    row.id += layer;
                    row.slice += layer;
                    row.age = frame - e.last;
                    bool selected = false;
                    for (const auto &ch : state)
                        selected |= ch.id == row.id;
                    if (!selected && row.age > 180)
                        continue;
                    const U priority = selected ? 0 : e.last == frame ? 1 : 2;
                    if (pass == priority)
                        out->list[n++] = row;
                }
            }
        }
        out->count = n;
    }
    InterlockedIncrement(&out->seq);
    for (U i = 0; i < channels; ++i)
    {
        auto &slot = out->slots[i];
        auto &ch = state[i];
        const U gen = slot.config;
        const U id = slot.wanted, bind = slot.bind;
        if ((gen & 1) || gen != slot.config)
            continue;
        InterlockedIncrement(&slot.seq);
        if (gen != ch.config)
        {
            ch = {};
            ch.config = slot.applied = gen;
            ch.id = slot.id = id;
            ch.bind = bind;
            slot.stamp = slot.width = slot.height = 0;
            slot.status = waiting;
        }
        if (ch.id)
        {
            bool found = false;
            for (U j = 0; j < limit && j < out->count; ++j)
                if (out->list[j].id == ch.id)
                {
                    found = true;
                    ch.format = out->list[j].format;
                    break;
                }
            if (!found || !supported(DXGI_FORMAT(ch.format)))
            {
                slot.status = found ? unsupported : missing;
                slot.stamp = 0;
                ch.live.Reset();
                for (auto &copy : ch.ring)
                    copy.pending = false;
            }
            else
            {
                consume(i);
                if (ch.live)
                    enqueue(i);
            }
        }
        InterlockedIncrement(&slot.seq);
    }
    std::lock_guard lock(recordingsGate);
    bool active = false;
    for (U i = 0; i < channels; ++i)
    {
        const auto &ch = state[i];
        active |= ch.id != 0;
        wanted[i] = {ch.id, ch.config, ch.bind, ch.next};
    }
    hasRequests = active;
}

extern "C" __declspec(dllexport) const char *NAME = "GlassPad DX11";
extern "C" __declspec(dllexport) const char *DESCRIPTION = "Instrument texture source for GlassPad.";
// Register callbacks only. ReShade owns the event lifecycle. Device setup
// and GPU work happen in those callbacks, outside loader initialization.
BOOL WINAPI DllMain(HINSTANCE mod, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH)
    {
        if (!reshade::register_addon(mod))
            return FALSE;
        register_event<addon_event::init_device>(start);
        register_event<addon_event::destroy_device>(stop);
        register_event<addon_event::init_resource_view>(viewCreated);
        register_event<addon_event::destroy_resource_view>(viewGone);
        register_event<addon_event::bind_render_targets_and_depth_stencil>(bound);
        register_event<addon_event::close_command_list>(closing);
        register_event<addon_event::execute_secondary_command_list>(secondary);
        register_event<addon_event::destroy_command_list>(discardRecording);
        register_event<addon_event::present>(present);
        register_event<addon_event::draw>(trace::draw);
        register_event<addon_event::draw_indexed>(trace::indexed);
        register_event<addon_event::destroy_swapchain>(reset);
    }
    else if (reason == DLL_PROCESS_DETACH)
    {
        reshade::unregister_addon(mod);
    }
    return TRUE;
}
