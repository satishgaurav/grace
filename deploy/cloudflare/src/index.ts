import { DurableObject } from "cloudflare:workers";

interface Env {
  GRACE: DurableObjectNamespace<Grace>;
  /** the site's password (a secret: `npx wrangler secret put GRACE_PASSWORD`); unset, nobody gets in */
  GRACE_PASSWORD?: string;
}

const PREFIX = "/grace";
const PORT = 8080;
// stop the container after an idle hour; the next visit starts it again (a few seconds)
const INACTIVITY_TIMEOUT_MS = 60 * 60 * 1000;

/** The Grace container (the repo's Dockerfile): FastAPI serving the API and the built UI on :8080. */
export class Grace extends DurableObject<Env> {
  private starting: Promise<void> | undefined;

  constructor(ctx: DurableObjectState, env: Env) {
    super(ctx, env);
    const container = ctx.container!;
    if (container.running) {
      void ctx.blockConcurrencyWhile(() => container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS));
    }
  }

  async fetch(request: Request): Promise<Response> {
    // concurrent requests share one start-up and readiness check
    this.starting ??= this.startAndWait().finally(() => {
      this.starting = undefined;
    });
    await this.starting;

    const url = new URL(request.url);
    url.protocol = "http:";
    url.host = "container";
    const forwarded = new Request(url, request);
    forwarded.headers.delete("host");
    return this.ctx.container!.getTcpPort(PORT).fetch(forwarded);
  }

  private async startAndWait(): Promise<void> {
    const container = this.ctx.container!;
    if (!container.running) {
      // the paid online part lookup stays off on the public site
      container.start({ env: { GRACE_LOOKUP: "0" }, enableInternet: false });
    }
    await container.setInactivityTimeout(INACTIVITY_TIMEOUT_MS);

    const port = container.getTcpPort(PORT);
    let lastError: unknown;
    for (let attempt = 0; attempt < 150; attempt++) {
      try {
        const res = await port.fetch("http://container/api/health", { signal: AbortSignal.timeout(1000) });
        await res.body?.cancel();
        if (!res.ok) throw new Error(`health check returned ${res.status}`);
        return;
      } catch (error) {
        lastError = error;
        await scheduler.wait(200);
      }
    }
    throw new Error(`Grace did not come up on port ${PORT}`, { cause: lastError });
  }
}

const sha256 = async (s: string) =>
  crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));

/** Whether the request carries the site's password (HTTP Basic: any username, compared in constant time). */
async function authorised(request: Request, password: string): Promise<boolean> {
  const header = request.headers.get("Authorization") ?? "";
  if (!header.startsWith("Basic ")) return false;
  let given: string;
  try {
    given = atob(header.slice(6));
  } catch {
    return false;
  }
  const typed = given.slice(given.indexOf(":") + 1);
  return crypto.subtle.timingSafeEqual(await sha256(typed), await sha256(password));
}

export default {
  async fetch(request, env): Promise<Response> {
    const url = new URL(request.url);
    // the whole site is behind a password, asked by the browser
    if (!env.GRACE_PASSWORD) {
      return new Response("Grace is closed: no password is set.", { status: 503 });
    }
    if (!(await authorised(request, env.GRACE_PASSWORD))) {
      return new Response("Grace needs a password.", {
        status: 401,
        headers: { "WWW-Authenticate": 'Basic realm="Grace", charset="UTF-8"', "Cache-Control": "no-store" },
      });
    }
    // the UI loads its assets and API relative to /grace/, so the bare path needs the slash
    if (url.pathname === PREFIX) {
      url.pathname = PREFIX + "/";
      return Response.redirect(url.toString(), 301);
    }
    if (!url.pathname.startsWith(PREFIX + "/")) return new Response("Not found", { status: 404 });

    url.pathname = url.pathname.slice(PREFIX.length);
    try {
      return await env.GRACE.getByName("main").fetch(new Request(url, request));
    } catch (error) {
      console.error("container request failed", error);
      return new Response("Grace is starting up - please reload in a few seconds.", {
        status: 503,
        headers: { "Retry-After": "5" },
      });
    }
  },
} satisfies ExportedHandler<Env>;
