# How we chose README examples

Which READMEs help someone try a project for the first time? We compared seven
open-source READMEs for that task. This is a small, handpicked sample, not a
ranking of all projects or a study of how quickly people learn. Stars measure
interest in a repository, not how well its README works.

[Prana et al.](https://arxiv.org/pdf/1802.06997) asked 20 software professionals
what they expected in a README. Their answers included usage, installation,
prerequisites, and licensing. The study describes reader expectations, not a
winning layout. We used three checks for the first-use task:

1. Does the README tell you how to install the tool or link directly to setup?
2. Does the first usage example include the command or import and a small input
   you can supply without fetching a separate project?
3. Does it show what success looks like, in text or an image?

## Examples that met all three checks

We ran these examples and compared the results with the READMEs. The links
point to the revisions we read.

| README | What we observed | What to borrow |
| --- | --- | --- |
| [pretty-bytes](https://github.com/sindresorhus/pretty-bytes/blob/a35ed21bb4169c0bf40942ffa2987a06b8cd2854/readme.md#usage) | In 7.2.0, `prettyBytes(1337)` returned `1.34 kB`. | Show the transformation in the opening line. |
| [slugify](https://github.com/sindresorhus/slugify/blob/99b35c2b0d6ccfad2b96ba9ce6997c6365b9a4b7/readme.md#usage) | In 4.0.1, `slugify('I ♥ Dogs')` returned `i-love-dogs`. | Choose input that shows why the function is useful. |
| [fd](https://github.com/sharkdp/fd/blob/d5e53849ce96ee1dd8a9a8daa50942bc820d7811/README.md#simple-search) | After we created the example file, `fd netfl` in 10.4.2 found `Software/python/imdb-ratings/netflix-details.py`. | Give the reader a reason to search, then explain the default. |
| [Rich](https://github.com/Textualize/rich/blob/7d1483398facc2a90e7dd247cf5a355980fb2d97/README.md#installing) | In 15.0.0, `python -m rich` printed the features table. | Give readers a way to check their own environment before they integrate the library. |

The other three illustrate where a newcomer might need another step.
[Click](https://github.com/pallets/click/blob/656c391b60c93f2cb052967f7e9c66a8d678900d/README.md)
shows a complete exchange but omits installation.
[ms](https://github.com/vercel/ms/blob/4ff48cec099f0514c3e9bbca18706c9c21122bfb/README.md#examples)
shows conversions before the import.
[ripgrep](https://github.com/BurntSushi/ripgrep/blob/3e85c6c148fdce38a99ceeb9d2780dc7b03b4a4f/README.md#quick-examples-comparing-tools)
starts its comparisons with a Linux kernel checkout. That makes sense for a
benchmark, but a first search can use a much smaller input.

## Plain English

The [International Plain Language Federation](https://www.iplfederation.org/advancing-standards)
explains ISO 24495-1. Its [definition of plain language](https://www.iplfederation.org/about-plain-language)
puts the reader's ability to find, understand, and use information first.
The [federal plain language guides](https://digital.gov/guides/plain-language),
adapted from plainlanguage.gov, give practical advice on wording and design.
We use these as editorial guidance, not a compliance test.
