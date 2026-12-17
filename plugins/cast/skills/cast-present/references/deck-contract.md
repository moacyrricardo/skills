# What a deck must provide

The companion targets the **rich-html deck shell** (`plugins/rich-html/templates/deck-shell.html`,
what rich-html's `presentation` produces). A deck made from the shell fits as it is. A
hand-made deck fits if it has the following.

## Required

| Element | Why |
| :-- | :-- |
| One HTML file, slides as `<section class="slide">` | The server counts and titles slides from these. If there are none, the companion refuses to start. |
| A `#N` hash (1-based) that shows slide N, with a `hashchange` listener | `/tv` follows the server by setting `location.hash`. The deck animates the change. |
| A 1280 × 720 `<main class="stage">` inside a `.viewport` | `tv-fit.js` scales the stage to the TV window and turns off the phone layout (`.reflow`). Without it the deck shows unscaled. |

## Used when present

| Element | Used for |
| :-- | :-- |
| `<title>` | The deck title on the remote and in the startup line. |
| `.over` (a kicker line) | Shown above the slide title on the remote. Also a title fallback. |
| `h1` / `h2` | The slide title on the remote and in the jump list. |
| `aria-label` on the section | The title fallback when there's no heading. |
| `.big`, or the first other `<p>` | The next title fallback. |
| `<aside class="notes">` | Speaker notes on the remote, as **plain text**. Formatting is dropped. |
| `.deck-bar`, `.deck-nav`, `#notes-panel` | Deck chrome, hidden on the TV. |
| A grid `body` | Forced to one `1fr` row on the TV, so hidden chrome doesn't collapse the stage. |

Title order: heading → `aria-label` → `.big` / first paragraph → `.over` → "Slide N". Titles
over 90 characters are clipped.

## Files next to the deck

The server only serves files the deck **references**: `src` and `href` attributes, and CSS
`url(…)` in `<style>` blocks and `style` attributes. Each one must resolve inside the deck's
folder. Any other file in that folder answers 404, as does a path outside it (`../`). Absolute
URLs (`https:`, `data:`, `//host`) are left to the browser. `url()` inside a separate CSS file
isn't followed, so inline the stylesheet or reference those files from the HTML.
A self-contained deck (images inlined as `data:` URIs) needs nothing served, and `--no-static`
turns static serving off entirely.

The allowlist is rebuilt when the deck file changes.

## Not supported

- Slides spread over several HTML files.
- Decks that pick slides another way (`?slide=`, a JS-only router) unless they also honour `#N`.
- Fragments or builds inside a slide. The remote moves whole slides.
