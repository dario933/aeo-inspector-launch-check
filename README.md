# AEO Inspector Launch Check

Check a generated website for launch mistakes before it goes live. Catch a forgotten `noindex`, broken JSON-LD, a vanished service area or a delivery deadline that slipped into JavaScript during a redesign.

The check runs on your runner with the Python standard library. It needs no account, API key or AI service. It makes no network requests and never executes the site's JavaScript.

## Add a launch check

Use an Ubuntu runner with Bash and Python 3.10 or newer. Add this step **after** your existing build. The example assumes that the build writes HTML to `dist/`. Replace the fictional business details with phrases your client approved.

```yaml
- name: Review the public pages
  uses: dario933/aeo-inspector-launch-check@v1.0.0
  with:
    directory: dist
    business: |
      index.html | Pine Street Heating
      service-area/index.html | Dayton, Ohio
    answers: |
      service-area/index.html | Saturday appointments available
      financing.html | Apply by June 30
```

Use a reviewed full commit SHA for a fixed version. A workflow that checks out your own repository typically needs only `contents: read`. This action never reads a GitHub token. Standard GitHub-hosted runners are [free for public repositories](https://docs.github.com/en/actions/concepts/billing-and-usage). Private repositories may incur GitHub runner charges.

## Did a redesign remove an answer?

Provide two separate output folders in the same workspace and add `baseline: previous-dist` to the example. If a phrase was present at the same path in the old build, the report marks it as lost. A phrase absent from both builds is simply missing. A required page that disappears generates a page error and one error per missing phrase. Only configured phrases count toward regressions.

Suppose the original page says “Saturday appointments available” and the new page only displays that answer after a script runs. The summary points you to `service-area/index.html` and line 1 of `answers`. Restore the answer to the HTML or ask the client to approve the change.

## Configure the review

| Input | Default | Behavior |
| --- | --- | --- |
| `directory` | `dist` | Build folder relative to the workspace. |
| `baseline` | Empty | Optional previous build. Use a separate folder with the old files already in place. |
| `business` | Empty | Required facts such as a name, phone number, service area or opening time. |
| `answers` | Empty | Required phrases that answer specific client questions. |
| `fail-on` | `error` | Use `warning` for a stricter gate or `never` for an advisory report. Invalid input always fails. |

For `business` and `answers`, use one rule per line. Write the exact build-relative path, a vertical bar and the required phrase. Use forward slashes and match filename case. Blank lines are ignored. The action checks literal substrings after collapsing whitespace, decoding HTML entities and folding case. Include enough surrounding words to avoid accidental matches. A paraphrase may need manual review.

If a phrase starts or ends with a digit, that edge must fall at a number boundary in both builds. For example, `$5` matches “Delivery costs $5.” and “For $5, we deliver.” It rejects `$50`, `$5.50` and `$5,000`. A rule for `21 days` rejects `121 days`.

With no phrases configured, the indexing and JSON-LD checks still run on every HTML file.

## Read the results

| Level | Finding | Next step |
| --- | --- | --- |
| Error | A robots, Googlebot or Bingbot meta tag contains `noindex` or `none`. | Review the indexing policy for this page. Limit the check to pages intended for search. |
| Error | A required page, business fact or answer is missing. | Check the route and rendered source against the approved copy. |
| Error | An embedded JSON-LD block has invalid JSON or an unexpected top-level shape. | Use a nonempty object or a nonempty array of nonempty objects. Check each block separately. |
| Warning | The page has no JSON-LD. | Consider whether structured data is useful and appropriate for this page. |

Each run reports numeric outputs `pages`, `errors`, `warnings` and `regressions`. The log and job summary show up to 50 findings, with errors first. They contain encoded page paths and rule line numbers. The action never prints page text or the required phrases. Keep confidential content and private filenames out of public builds.

## Scope and limits

- This is a static review. It cannot confirm indexing, rankings, crawler visits, citations, HTTP headers or server behavior.
- The parser ignores scripts, styles, templates, noscript content, titles, SVGs, iframes, text areas and common hidden markup when looking for phrases. It does not apply stylesheets or run a browser. Use well-formed HTML and review ambiguous results by hand.
- JSON-LD checks cover syntax and basic shape. They do not establish schema correctness or rich result eligibility.
- Each build may contain up to 500 UTF-8 `.html` or `.htm` files, 2 MiB per file, 48 MiB in total, 20,000 directory entries and 256 levels of HTML nesting. The combined limit is 100 rules, each with a phrase of up to 500 normalized characters.
- Use stable build directories without symlinks, junctions or hard-linked HTML files. Do not modify them during the check. Give each build a named subdirectory with no dot segments.
- To run locally from the workspace root, use `python3 -I -S /path/to/check.py`. The optional environment variables are `AEO_DIRECTORY`, `AEO_BASELINE`, `AEO_BUSINESS`, `AEO_ANSWERS` and `AEO_FAIL_ON`. Exit codes are 0 for pass, 1 for findings at your chosen threshold and 2 for input or file problems.

## Client handoff and support

After launch, you can run a separate [free public website check and create a client assessment](https://aeoinspector.com/for-agencies?utm_source=placement-1933). Use only public pages you have permission to check. This action never sends your site to that service.

Report problems in [GitHub Issues](https://github.com/dario933/aeo-inspector-launch-check/issues) with a minimal fictional example. Remove customer data, credentials and private URLs.

[MIT license](LICENSE) · Orion CMD LLC
