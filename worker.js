// Cloudflare Worker：同源代理 Supabase Auth & REST API + 静态站点托管
// 解决中国大陆直连 *.supabase.co 缓慢或被拦截的问题，彻底免梯子注册/登录/读写自选！

const SUPABASE_ORIGIN = "https://utmhzsooxwyfbpzixfkg.supabase.co";

export default {
  async fetch(request, env) {
    const incomingUrl = new URL(request.url);

    // 静态网页与数据文件交由 Cloudflare Static Assets 免费无限流量分发
    if (!incomingUrl.pathname.startsWith("/sb/") && incomingUrl.pathname !== "/sb") {
      return env.ASSETS.fetch(request);
    }

    // 处理 CORS 预检
    if (request.method === "OPTIONS") {
      return new Response(null, {
        status: 204,
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET,POST,PUT,PATCH,DELETE,OPTIONS",
          "Access-Control-Allow-Headers": "apikey,authorization,content-type,prefer,x-client-info",
        },
      });
    }

    // 去掉 /sb 前缀，保留完整路径与查询参数
    const subPath = incomingUrl.pathname.replace(/^\/sb(\/|$)/, "/");
    // 安全白名单：只代理本应用需要的 Supabase Auth 与 REST 接口
    if (!subPath.startsWith("/auth/v1/") && !subPath.startsWith("/rest/v1/")) {
      return new Response(JSON.stringify({ error: "Forbidden proxy path" }), {
        status: 403,
        headers: { "Content-Type": "application/json" },
      });
    }

    const targetUrl = `${SUPABASE_ORIGIN}${subPath}${incomingUrl.search}`;

    const forwardHeaders = new Headers();
    const passThrough = ["apikey", "authorization", "content-type", "prefer", "accept", "x-client-info"];
    for (const key of passThrough) {
      const val = request.headers.get(key);
      if (val) forwardHeaders.set(key, val);
    }

    const init = {
      method: request.method,
      headers: forwardHeaders,
      redirect: "manual",
    };
    if (request.method !== "GET" && request.method !== "HEAD") {
      init.body = await request.arrayBuffer();
    }

    try {
      const upstream = await fetch(targetUrl, init);
      const respHeaders = new Headers();
      const copyResp = ["content-type", "content-range", "x-total-count"];
      for (const key of copyResp) {
        const val = upstream.headers.get(key);
        if (val) respHeaders.set(key, val);
      }
      respHeaders.set("Cache-Control", "no-store");
      respHeaders.set("Access-Control-Allow-Origin", "*");

      return new Response(upstream.body, {
        status: upstream.status,
        statusText: upstream.statusText,
        headers: respHeaders,
      });
    } catch (err) {
      return new Response(JSON.stringify({ error: "Upstream proxy failed", message: String(err) }), {
        status: 502,
        headers: { "Content-Type": "application/json" },
      });
    }
  },
};
