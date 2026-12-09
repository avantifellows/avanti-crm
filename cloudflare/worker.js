// Cloudflare Worker: reverse-proxy crm.avantifellows.org -> the Cloud Run web app.
// Cloud Run domain mappings aren't available in asia-south1, so we front the
// run.app URL with a Worker. The browser sees crm.avantifellows.org (cookies +
// OAuth redirects bind to it); Cloud Run sees its own *.run.app Host.
//
// Deploy: set a Workers route `crm.avantifellows.org/*` -> this Worker
// (Cloudflare dash → Workers & Pages, or `wrangler deploy`). DNS: an A/AAAA or
// CNAME record for `crm` that's PROXIED (orange cloud) so the route applies.
const ORIGIN = "https://avanti-crm-web-l4yfjz2ora-el.a.run.app";

export default {
  async fetch(request) {
    const url = new URL(request.url);
    const target = ORIGIN + url.pathname + url.search;
    // Re-issue the request to the Cloud Run origin. fetch() sets the Host
    // header to the origin automatically; method, headers, body, and cookies
    // are carried over. Set-Cookie comes back bound to crm.avantifellows.org.
    const proxied = new Request(target, request);
    proxied.headers.set("X-Forwarded-Host", url.host);
    proxied.headers.set("X-Forwarded-Proto", "https");
    return fetch(proxied, { redirect: "manual" });
  },
};
