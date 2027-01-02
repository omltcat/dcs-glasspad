/*
 * DCS GlassPad — F-4E Phantom II (v2 primitives edition) page bootstrap.
 *
 * Stamps the single-source-of-truth <template> board into the shared
 * Layer-3 .gp-stage before the page module runs.  Both pages keep their
 * cockpit markup inside <template id="..."> so Panel Studio renders the
 * exact same DOM through studio/pack.json.
 */
(() => {
  "use strict";

  /** @type {Array<[string, string]>} host element id -> template id */
  const hosts = [
    ["wso-stage", "wso"],
    ["nav-stage", "nav"],
  ];

  for (const [hostId, templateId] of hosts) {
    const host = document.getElementById(hostId);
    const template = document.getElementById(templateId);
    if (!host || !(template instanceof HTMLTemplateElement)) continue;
    host.append(template.content.cloneNode(true));
  }
})();
