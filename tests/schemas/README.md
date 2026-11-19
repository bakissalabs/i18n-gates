# Report schemas

The schemas the tests validate the `sarif`, `gitlab` and `junit` outputs against. Each vendored
file is kept byte for byte as published; update one by downloading it again from its source.

| File | Source | License |
| --- | --- | --- |
| `sarif-schema-2.1.0.json` | OASIS SARIF 2.1.0 Errata 01, <https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json> | Copyright OASIS Open 2020, distributed under the OASIS IPR Policy |
| `codeclimate.json` | The schema GitLab's Code Quality parser validates each issue against: `app/validators/json_schemas/codeclimate.json` in gitlab-org/gitlab at commit `f823634d88c35b995fe4795f037b5e48c61251d7`, <https://gitlab.com/gitlab-org/gitlab/-/blob/f823634d88c35b995fe4795f037b5e48c61251d7/app/validators/json_schemas/codeclimate.json> | MIT, Copyright GitLab Inc. |
| `code-quality.json` | Written for these tests from GitLab's documentation of the report format, <https://docs.gitlab.com/ci/testing/code_quality/#code-quality-report-format>; stricter than `codeclimate.json` | MIT, as this repository |
| `junit-10.xsd` | The JUnit schema of the Jenkins xUnit plugin, `src/main/resources/org/jenkinsci/plugins/xunit/types/model/xsd/junit-10.xsd` in jenkinsci/xunit-plugin at commit `ae25da5089d4f94ac6c4669bf736e4d416cc4665`, <https://github.com/jenkinsci/xunit-plugin/blob/ae25da5089d4f94ac6c4669bf736e4d416cc4665/src/main/resources/org/jenkinsci/plugins/xunit/types/model/xsd/junit-10.xsd> | MIT, Copyright 2014 Gregory Boissinot (header of the file) |
