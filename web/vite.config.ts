import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { readFileSync, realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { defineConfig, lazyPlugins, type Plugin } from "vite-plus";

const pkg = JSON.parse(readFileSync("package.json", "utf8")) as {
  version: string;
  dependencies: Record<string, string>;
  devDependencies: Record<string, string>;
};

type Meta = {
  name: string;
  version: string;
  license?: string;
  homepage?: string;
  repository?: string | { url?: string };
};

function meta(dir: string): Meta | null {
  try {
    return JSON.parse(readFileSync(join(dir, "package.json"), "utf8")) as Meta;
  } catch {
    return null;
  }
}

const link = (m: Meta) => {
  const repo = typeof m.repository === "string" ? m.repository : m.repository?.url;
  const url = (m.homepage || repo || `https://www.npmjs.com/package/${m.name}`)
    .replace(/^git\+/, "")
    .replace(/^git:\/\//, "https://")
    .replace(/\.git$/, "")
    .replace(/^github:/, "");
  // npm's shorthand "owner/repo" means a GitHub repository
  return /^[\w.-]+\/[\w.-]+$/.test(url) ? `https://github.com/${url}` : url;
};

/** ``virtual:open-source``: the npm packages the UI uses - name, version, licence, link - read from the
 * installed packages when the app is built, so the About dialog never goes stale. */
function openSourceList(): Plugin {
  const id = "virtual:open-source";
  const entry = (m: Meta | null, role: "app" | "build", as?: string) =>
    m && { name: as ?? m.name, version: m.version, license: m.license ?? "", url: link(m), role };
  return {
    name: "powertree-open-source",
    resolveId: (source) => (source === id ? "\0" + id : undefined),
    load(resolved) {
      if (resolved !== "\0" + id) return;
      const app = Object.keys(pkg.dependencies).map((n) =>
        entry(meta(join("node_modules", n)), "app"),
      );
      const build = Object.keys(pkg.devDependencies)
        .filter((n) => !n.startsWith("@types/") && n !== "vite") // "vite" is Vite+'s own build, listed below
        .map((n) => entry(meta(join("node_modules", n)), "build"));
      // the toolchain Vite+ bundles: pnpm installs its dependencies next to it
      const vp = dirname(realpathSync("node_modules/vite-plus"));
      const bundled = [
        entry(meta(join(vp, "vite")), "build", "Vite (+ Rolldown) - in Vite+"),
        ...["vitest", "oxlint", "oxfmt"].map((n) =>
          entry(meta(join(vp, n)), "build", `${n} - in Vite+`),
        ),
      ];
      const all = [...app, ...build, ...bundled].filter(Boolean);
      return `export const packages = ${JSON.stringify(all)};`;
    },
  };
}

// https://vite.dev/config/
export default defineConfig({
  // the path the app is served under; POWERTREE_BASE=/tool/powertree/ for satishgaurav.com/tool/powertree
  base: process.env.POWERTREE_BASE || "/",
  fmt: {},
  lint: {
    plugins: ["react", "typescript", "oxc"],
    rules: {
      "react/rules-of-hooks": "error",
      "react/only-export-components": [
        "warn",
        {
          allowConstantExport: true,
        },
      ],
      "vite-plus/prefer-vite-plus-imports": "error",
    },
    options: {
      typeAware: true,
      typeCheck: true,
    },
    jsPlugins: [
      {
        name: "vite-plus",
        specifier: "vite-plus/oxlint-plugin",
      },
    ],
  },
  plugins: lazyPlugins(() => [react(), tailwindcss(), openSourceList()]),
  define: { __APP_VERSION__: JSON.stringify(pkg.version) },
  // the Python API (uv run powertree-web) answers /api while the dev server serves the UI
  server: { proxy: { "/api": "http://127.0.0.1:8765" } },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"] },
});
