/** PowerTree's version (web/package.json), set at build time. */
declare const __APP_VERSION__: string;

declare module "virtual:open-source" {
  /** The npm packages the UI uses, read from the installed packages when the app is built. */
  export const packages: {
    name: string;
    version: string;
    license: string;
    url: string;
    role: "app" | "build";
  }[];
}
