# agent-skills

![Python](https://img.shields.io/badge/python-3.10%2B-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

Four [Agent Skills](https://agentskills.io) for checking an AI project before it goes public. Each one
is a `SKILL.md` that tells Claude Code how to do the check, plus a script for the part that should not
be left to judgement. The scripts use only the Python standard library and also work on their own.

| Skill | What it answers |
| --- | --- |
| [check-reported-numbers](skills/check-reported-numbers/SKILL.md) | Does every score in the README match a result file? |
| [score-retrieval](skills/score-retrieval/SKILL.md) | Did the change to search or RAG really help, or is it noise? |
| [review-agent-inputs](skills/review-agent-inputs/SKILL.md) | Which outside text can steer the agent, and what could it do? |
| [check-fixtures-for-real-data](skills/check-fixtures-for-real-data/SKILL.md) | Is there a real person's data in the test files? |

## Install

In Claude Code:

```text
/plugin marketplace add Haider-Malik-dev/agent-skills
/plugin install ai-project-checks@haider-malik-dev
```

Or copy a single folder from `skills/` into `.claude/skills/` in your project. After that, ask for the
check in your own words, for example "are the numbers in this README still right?".

## Using a script directly

```console
$ python skills/check-reported-numbers/scripts/check_numbers.py README.md --results reports/*.json
README.md:17  0.59014    scores_group.json: models[glm].deviance
README.md:17  0.2849     scores_group.json: models[glm].gini
...
```

It allows for rounding and for 0.91 written as 91%. A number that matches nothing is marked `NO SOURCE`
and the exit code is 1, so it also works in CI. Numbers that come from somewhere else, such as a price
or a version, can be listed with `--known 0.25 2.16` so that they do not fail the check.

## What they found in my own projects

I ran them on my other repositories while writing them.

- `review-agent-inputs` lists model calls. My projects turned out to use `client.beta.messages.create`,
  which the first version of [llm-trace](https://github.com/Haider-Malik-dev/llm-trace) did not record.
  It does now.
- `check-fixtures-for-real-data` flagged 16 values in
  [pii-redactor](https://github.com/Haider-Malik-dev/pii-redactor). All were invented, but several were
  numbers reserved for examples that the script did not know, such as the UK ranges for film and
  television. With those added it reported 5. It now reads phone numbers without a country code and
  values inside JSON strings as well, and reports 34 at commit `73001b8`: the 29 new ones are four
  invented Pakistani numbers, repeated. I found no range that Pakistan reserves for examples, so those
  have to be judged by eye.
- `check-reported-numbers` leaves 10 of 99 numbers in the README of
  [intent-classifier](https://github.com/Haider-Malik-dev/intent-classifier) without a source, at commit
  `89c7071` and with `--results reports/*/metrics.json`. Five are validation scores and training times
  that those files do not hold. The rest are a version number, a model size, an estimate that the text
  explains and a setting that is named twice.

## Limits

- The scripts are tested. How reliably Claude picks each skill from its description is not measured.
- `check-reported-numbers` knows that a value exists in the results, not that the sentence credits it to
  the right model. The skill asks Claude to compare the two. It takes `numpy>=2.0` for a version and
  leaves it out, and does the same with `recall>=0.95` if there are no spaces.
- `review-agent-inputs` parses Python files and Jupyter notebooks only and lists places to read. It does
  not find vulnerabilities. In a notebook it leaves out shell commands (`!`, `%%bash`), and it numbers
  the cells from the top, text cells included.
- `check-fixtures-for-real-data` looks for emails, phone numbers, cards, IBANs and US social security
  numbers. Names and addresses need a person, or a tool such as pii-redactor. A phone number without a
  country code has to look like one from the US, the UK or Pakistan. One that starts with its country
  code but has no `+` or `00` is found only if it is a mobile from Pakistan or the UK.

## Tests

```bash
pip install pytest pyyaml ruff
pytest
```

They cover the scripts, and check that every `SKILL.md` follows the format and mentions only files that
exist.

## License

MIT
