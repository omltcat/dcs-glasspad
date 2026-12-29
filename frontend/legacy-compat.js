// Skip comments, URLs and quoted strings when converting lengths in styles.css.
function convertLengths(css, units) {
  const tokens = /\/\*[\s\S]*?\*\/|url\([^)]*\)|"[^"]*"|'[^']*'|(-?\d*\.?\d+)(dvh|cq[wh])\b/g;
  return css.replace(tokens, (token, value, unit) =>
    units.includes(unit) ? `calc(${value} * var(--${unit}))` : token
  );
}

export async function applyLegacyLayout({ needsDvh, needsCq }) {
  // The CSSOM has already discarded declarations with unsupported units.
  const link = document.getElementById("panel-styles");
  const response = await fetch(link.href, { cache: "force-cache" });
  if (!response.ok) throw new Error(`Stylesheet request failed (${response.status})`);
  const css = await response.text();
  const units = [];
  const style = document.createElement("style");
  // Older Chromium aligns button grid items to flex-start by default.
  let overrides = ".ap-mode-btn { align-items: stretch; }";

  if (needsDvh) {
    units.push("dvh");
    const updateHeight = () => {
      const height = window.visualViewport?.height || window.innerHeight;
      document.documentElement.style.setProperty("--dvh", `${height / 100}px`);
    };
    updateHeight();
    window.addEventListener("resize", updateHeight);
    window.visualViewport?.addEventListener("resize", updateHeight);
  }

  if (needsCq) {
    units.push("cqw", "cqh");
    const panels = ".ap-strip, .panel-left, .panel-right, .screen";
    const observer = new ResizeObserver((entries) => {
      for (const { target, contentRect } of entries) {
        target.style.setProperty("--content-cqw", `${contentRect.width / 100}px`);
        target.style.setProperty("--content-cqh", `${contentRect.height / 100}px`);
      }
    });
    document.querySelectorAll(panels).forEach((panel) => observer.observe(panel));

    // A container's own padding uses its parent's units. Only descendants
    // should inherit the measured content box, including new display text.
    overrides += `
      :root { --cqw: 1vw; --cqh: var(--dvh, 1dvh); }
      :is(${panels}) > * { --cqw: var(--content-cqw); --cqh: var(--content-cqh); }
    `;
  }

  style.textContent = convertLengths(css, units) + overrides;
  link.replaceWith(style);
}
