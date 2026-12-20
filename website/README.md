# mscbox website (mscbox.com)

Static marketing + API documentation site. No build step — plain HTML/CSS, so it
can be hosted anywhere for free. Branding assets live in `assets/` (copied from
`branding/mscbox-app-assets-v2`).

## Preview locally

Any static server works, e.g.:

```bash
cd website
python -m http.server 8080
# open http://localhost:8080
```

## Deploy — GitHub Pages (recommended)

`.github/workflows/pages.yml` deploys this folder automatically on every push to
`main` that touches `website/`. One-time setup:

1. Repo **Settings → Pages → Source** = **GitHub Actions**
2. Push any change under `website/` (or run the workflow manually)
3. In the same settings page, set **Custom domain** to `mscbox.com` and tick
   *Enforce HTTPS* once the certificate provisions

DNS for `mscbox.com` (apex domain): add an A record pointing at GitHub Pages'
IPs (`185.199.108.153`, `185.199.109.153`, `185.199.110.153`, `185.199.111.153`)
or a CNAME to `msc-network.github.io` for a subdomain. The included `CNAME` file
pins the domain in every deployment.

## Deploy — Netlify (alternative)

Drag-and-drop the `website/` folder onto https://app.netlify.com/drop, or connect
the repo with publish directory `website` and no build command. Then set
`mscbox.com` as the primary domain in Netlify's domain settings and follow their
DNS instructions. (Delete or ignore `CNAME` — Netlify manages domains itself.)

## Structure

| File | Purpose |
|---|---|
| `index.html` | Marketing landing page |
| `api.html` | Full HTTP API reference for the mscbox service |
| `styles.css` | Shared styles (dark theme, teal #0094AA brand accent) |
| `CNAME` | GitHub Pages custom domain pin (mscbox.com) |
| `assets/` | Logo, wordmarks, favicon |

## Keeping the API docs honest

`api.html` mirrors the endpoints in `mscbox/service.py`. When you add or change
an endpoint, update `api.html` in the same commit — and note it in CHANGELOG.md.