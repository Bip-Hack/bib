# `site/`: BIP's download landing page

A static page (HTML, one CSS file, one small script, no build step) that sells BIP and hands Mac users the download.
It is separate from `web/`, which is the interactive React showcase.

## Run it locally

```bash
python3 -m http.server 8731 --bind 127.0.0.1 --directory site
```

Then open <http://127.0.0.1:8731/>.

## Sections

1. Header: BIP mark and wordmark; a live notch at top centre whose eyes blink and glance at the cursor, with a dot-matrix glow pouring out of it (canvas, about 30 fps, paused off screen and frozen under `prefers-reduced-motion`).
2. Hero: headline, the 259 ms offline claim, **Download for Mac** (Apple logo) and **View on GitHub**.
3. Stage: a real retina capture of the BIP Control Room.
4. Five feature rows with a sticky copy column: the notch glass panel (real capture), a voice transcript with a working Spicy / Clean switch, benchmark bars against GPT-6 Astra and Gemini 4 Neon, the crimson safety freeze (real capture), and the local loop as a stack.
5. "The whole bill.": BIP for Mac ($0) next to training BIP's brain on Distil Labs ($7.10).
6. Eight questions and answers, then the footer with team credits.

Numbers come from `bip/README.md` and `bip/out/eval/`.
Colours and type follow `design/BIP_DESIGN.md`; fonts are the same files `web/` ships (General Sans, Switzer, Fragment Mono).

## The download link

Every **Download for Mac** button points at `https://github.com/Bip-Hack/bib#quickstart`, because no release carries a packaged app yet.
When a release ships a `.dmg` or zipped `Bip.app`, point all three buttons at the asset in one go:

```bash
sed -i '' 's#https://github.com/Bip-Hack/bib\#quickstart#https://github.com/Bip-Hack/bib/releases/download/<tag>/<asset>#g' site/index.html
```

## Publishing (not live yet)

`.github/workflows/pages.yml` deploys `site/` to GitHub Pages, but only when someone runs it by hand (`workflow_dispatch`); nothing deploys on push.
Before the first run:

1. Make the repository public, or use a plan that allows Pages on private repositories. While the repo is private, every GitHub link on the page shows a 404 to visitors.
2. In Settings, Pages, set the source to "GitHub Actions".
3. Run the workflow: `gh workflow run pages.yml`.

All paths in the page are relative, so it works both at a custom domain root and under `/<repo>/`.
