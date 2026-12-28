"use strict";
/* Online demo only: answers requests from saved results instead of a server. */

function savedKey(value) {
  if (Array.isArray(value)) return `[${value.map(savedKey).join(",")}]`;
  if (value === null || typeof value !== "object") return JSON.stringify(value);
  const used = Object.keys(value).sort().filter((key) => value[key] !== null && !(Array.isArray(value[key]) && !value[key].length));
  return `{${used.map((key) => `${JSON.stringify(key)}:${savedKey(value[key])}`).join(",")}}`;
}

window.fetch = async (path, options) => {
  const body = path !== "/api/count" ? SAVED[path] : SAVED.answers[savedKey(JSON.parse(options.body))] || {
    status: "refused", reason: "not_saved", count: null, steps: [],
    message: "This online copy holds a fixed set of saved answers. Try one of the examples, or run the project to ask any question.",
  };
  return { ok: true, json: async () => structuredClone(body) };
};
