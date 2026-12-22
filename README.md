# Malmö Lunch Scout

Five restaurant links and a conservative automatic menu snapshot, designed for sharing via GitHub Pages.

## Publish
1. Create a **public** GitHub repository named `malmo-lunch-scout`.
2. Upload **all files and folders** from this package, preserving `.github/workflows/update.yml`.
3. In **Settings → Pages**, choose **Deploy from a branch**, branch **main**, folder **/(root)**, then Save.
4. Under **Actions → Refresh lunch menus**, select **Run workflow** to create the first live `menus.json`.
5. Your URL will usually be `https://YOUR-GITHUB-USERNAME.github.io/malmo-lunch-scout/`.

## Automation and limitations
- GitHub Actions checks at 06:17 and 07:17 UTC on weekdays, covering approximately 08:17 local time in summer and winter respectively (both runs are harmless). Runs may be delayed or skipped.
- The collector marks a menu current **only if the HTML page explicitly mentions the current ISO week**. Otherwise it reports unavailable. This prevents older menus from being mistaken for current ones.
- The current collector provides **source excerpts**, not guaranteed parsed dishes by weekday. PDF-only menus, dynamic sites and layout changes require a dedicated parser. Verify each restaurant before relying on automatic coverage.
- All content and site are public on GitHub Pages. No account details or private data should be added.
- To run locally: `python update_menus.py`. The hosted page reads `menus.json`; opening the HTML directly may not load that JSON due to browser file security rules.
