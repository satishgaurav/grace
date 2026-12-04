import { DurableObject } from "cloudflare:workers";

interface Env {
  POWERTREE: DurableObjectNamespace<PowerTree>;
}

const PREFIX = "/tool/powertree";
const PORT = 8080;
// stop the container after an idle hour; the next visit starts it again (a few seconds)
const INACTIVITY_TIMEOUT_MS = 60 * 60 * 1000;

/** The PowerTree container (the repo's Dockerfile): FastAPI serving the API and the built UI on :8080. */
export class PowerTree extends DurableObject<Env> {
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
      container.start({ env: { POWERTREE_LOOKUP: "0" }, enableInternet: false });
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
    throw new Error(`PowerTree did not come up on port ${PORT}`, { cause: lastError });
  }
}

export default {
  async fetch(request, env): Promise<Response> {
    const url = new URL(request.url);
    // the site's home page is PowerTree for now: a temporary redirect, so a real home page can replace it later
    if (url.pathname === "/") return Response.redirect(`${url.origin}${PREFIX}/${url.search}`, 302);
    // the UI loads its assets and API relative to /tool/powertree/, so the bare path needs the slash
    if (url.pathname === PREFIX) {
      url.pathname = PREFIX + "/";
      return Response.redirect(url.toString(), 301);
    }
    if (!url.pathname.startsWith(PREFIX + "/")) return new Response("Not found", { status: 404 });

    url.pathname = url.pathname.slice(PREFIX.length);
    try {
      return await env.POWERTREE.getByName("main").fetch(new Request(url, request));
    } catch (error) {
      console.error("container request failed", error);
      return new Response("PowerTree is starting up - please reload in a few seconds.", {
        status: 503,
        headers: { "Retry-After": "5" },
      });
    }
  },
} satisfies ExportedHandler<Env>;
