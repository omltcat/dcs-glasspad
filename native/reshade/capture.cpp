// GlassPad DX11 instruments. Only consumes public ReShade add-on events.
// ReShade loads this DLL as GlassPad.addon64 in the DX11 host. Rendering stays
// with the host. The add-on observes public view events and copies only the
// textures requested by one local GlassPad worker (backend/reshade.py).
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
enum Status : U { waiting, ready, missing, unsupported, failed };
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

// Workers own their recording state. Only ExecuteCommandList transfers
// staging references to the immediate thread. Never Map a deferred context.
struct Recording
{
    Channel slots[channels];
};
static std::mutex recordingsGate;
static std::atomic_bool hasRequests{false};
static std::unordered_map<api::command_list *, Recording> recordings;
struct Selection { U id, config, bind; Clock::time_point next; };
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
    mapping = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE | SEC_RESERVE, 0, base + channels * stride, key);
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
            const U v = reinterpret_cast<const U *>(src)[x];
            p[3] = 255;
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
    if (!copy.staging || copy.width != d.Width || copy.height != d.Height ||
        copy.format != ch.format || msaa != bool(copy.resolved.Get()))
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
static void flushWorker(Recording &work, ID3D11DeviceContext *ctx, U count,
                        const api::resource_view *views, bool closing)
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
        if (!recorded.ring[0].pending || recorded.config != ch.config ||
            recorded.id != ch.id || Clock::now() < ch.next)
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
        register_event<addon_event::destroy_swapchain>(reset);
    }
    else if (reason == DLL_PROCESS_DETACH)
    {
        reshade::unregister_addon(mod);
    }
    return TRUE;
}
