# One-pager template (Secfix design)

You don't need to design anything. Fill this template with your content and render it to PDF.

- `onepager_template.html`: Jinja2 template, A4, Secfix colors and fonts
- `example_kleefeld_data.json`: the fields the template expects (example 1 from `followup_examples/`)
- `example_kleefeld_data_onepager.pdf`: what the result looks like
- `platform_home_base.png` + `fonts/`: our platform screenshot. `render.py` personalises it per call: "Hi <first name of the main contact>!" and "<company>'s estimated compliance health score"
- Customer logo (top right): set `company_logo` in the JSON to a file path (relative to the JSON) or a data URL. Leave it out or `null` and the company name is shown instead
- `render.py`: `python render.py example_kleefeld_data.json out.pdf` (needs `jinja2`, `pillow` and `playwright`; run `playwright install chromium` once)

You may change the template or render differently, as long as the result looks like this.
