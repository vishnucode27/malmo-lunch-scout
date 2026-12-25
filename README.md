# Malmö Lunch Scout

Five restaurant links and a conservative automatic menu snapshot, designed for sharing via GitHub Pages.

## Stage 1 architecture

- `restaurants.json` is the central restaurant registry. It owns IDs, names, official URLs, enabled state and parser selection.
- `menus.json` contains only version 2 menu data and diagnostics. It does not define the restaurant list.
- `registry.py` validates the registry and provides add, disable, re-enable and delete operations.
- `menu_contract.py` validates the strict version 2 data contract.
- `parsers/base.py` defines the common parser interface.
- `parsers/miamarias.py`, `parsers/p2.py`, `parsers/varv.py` and `parsers/ubatshallen.py` are restaurant-specific parsers. The P2 adapter parses its weekday `GREEN`, `LOCAL` and `WORLD WIDE` slots, the Varv adapter parses the dedicated `#varv-lunch` HTML section, and the Ubåtshallen adapter parses Swedish weekday/category labels embedded in WordPress paragraphs. These adapters classify only from source structure and dish text and keep ambiguous text as `not_confirmed`.

The parsers are deliberately conservative. A source must explicitly identify the current ISO week and year. Partial extraction produces `not_confirmed` states and never produces `absent`. The MiaMarias parser follows the source's weekday tabs through their `aria-controls`/`role="tabpanel"` links rather than relying on flattened text order. The P2 source currently publishes a week number without a year, so a live P2 snapshot is not considered current until the source provides verifiable year information. Varv's live page was observed with a normal-looking Week 51 lunch section but no year while the current period was Week 52; this is structural evidence only, not production freshness verification. Ubåtshallen's homepage currently reports a Christmas closure from 21 December to 4 January while its menu page still exposes an older Week 51 menu, so it remains pending fresh post-holiday verification.

## Version 2 contract additions

- `current.weekly_categories.vegetarian` may contain one verified weekly vegetarian category without duplicating it under every weekday. It includes `scope: "week"`, an explicit `applies_to` weekday list, state, coverage and the original `text_sv` plus evidence references.
- A confirmed daily vegetarian category takes precedence over a weekly vegetarian fallback. A closed day always prevents weekly display. Unverified weekly data is rejected by contract validation.
- `current.freshness.failure_reason` is optional for backward compatibility when freshness is unknown, but producers set it for known failures. Supported values are `missing_iso_period`, `previous_period`, `wrong_period`, `incomplete_source`, `source_unavailable` and `holiday_closure`. Verified current data cannot contain a failure reason.
- A closed day may include a `closure` object with `origin: "official_source"` or `origin: "configured_registry"`, a reason and evidence references. Older records without this optional object remain valid.

## Managing restaurants

Edit `restaurants.json` and keep IDs stable:

- **Add:** append a unique object with `id`, `name`, `official_url`, `enabled` and `parser`.
- **Disable temporarily:** set `enabled` to `false`. The collector skips the restaurant without deleting its configuration.
- **Re-enable:** set `enabled` back to `true`.
- **Delete:** remove the complete registry object. This is appropriate only when the restaurant should no longer be part of the application.
- **Record a planned closure:** add a `closure_periods` entry with `start_on`, `end_on` and `reason`. Closure metadata is advisory: scheduled collection continues, and the collector never assumes reopening merely because `end_on` has passed. A fresh source must show that normal service has resumed.

Use the functions in `registry.py` for scripted management: `add_restaurant`, `set_enabled` and `remove_restaurant`. Run the tests after every registry change.

Only parsers registered in `update_menus.py` can collect menus. Unimplemented parsers are emitted as unavailable and never produce current dishes.

## Frontend design assets

- The header photograph is [`assets/beijers-bro.jpg`](assets/beijers-bro.jpg), a locally stored 960px derivative of [Beijers bro på kvällen, Västra hamnen, Malmö, augusti 2025](https://commons.wikimedia.org/wiki/File:Beijers_bro_p%C3%A5_kv%C3%A4llen,_V%C3%A4stra_hamnen,_Malm%C3%B6,_augusti_2025.jpg).
- Photograph author: Jin Zan. The Wikimedia Commons file page identifies it as the author's own work and makes it available under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/).
- [`design-preview.html`](design-preview.html) is a clearly labelled visual demonstration using synthetic dishes. It is not loaded by production [`index.html`](index.html), and it never writes to [`menus.json`](menus.json).

## Publish
1. Create a **public** GitHub repository named `malmo-lunch-scout`.
2. Upload **all files and folders** from this package, preserving `.github/workflows/update.yml`.
3. In **Settings → Pages**, choose **Deploy from a branch**, branch **main**, folder **/(root)**, then Save.
4. Under **Actions → Refresh lunch menus**, select **Run workflow** to create the first live `menus.json`.
5. Your URL will usually be `https://YOUR-GITHUB-USERNAME.github.io/malmo-lunch-scout/`.

## Automation and limitations
- GitHub Actions checks at 06:17 and 07:17 UTC on weekdays, covering approximately 08:17 local time in summer and winter respectively (both runs are harmless). Runs may be delayed or skipped.
- The collector marks a menu current only when the parser verifies both the current ISO week and ISO year. Otherwise it emits non-displayable states. This prevents older menus from being mistaken for current ones.
- The collector now produces structured version 2 menu records with source hashes, parser versions, evidence, weekday states, structured freshness failures and diagnostics. MiaMarias, P2, Varv and Ubåtshallen have implemented restaurant-specific parsers; Lokal 17 remains unimplemented because its current source is a holiday-themed image without reliable menu text.
- All content and site are public on GitHub Pages. No account details or private data should be added.
- To run tests: `python -m unittest discover -s tests -v`.
- To run the collector locally: `python update_menus.py`. The hosted page reads `menus.json`; opening the HTML directly may not load that JSON due to browser file security rules.
