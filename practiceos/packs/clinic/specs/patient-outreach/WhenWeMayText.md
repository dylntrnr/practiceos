{
  "type": "test",
  "job": "patient-outreach",
  "status": "draft",
  "observed": "seed example: replace with the rules your staff follow today"
}
# When we may text or call a patient

| decision:MaySend | | | |
| --- | --- | --- | --- |
| hour | opted out | phone | allowed? |
| 9 | no | 555-010-1000 | yes |
| 7 | no | 555-010-1000 | quiet hours |
| 20 | no | 555-010-1000 | quiet hours |
| 12 | yes | 555-010-1000 | opted out |
| 12 | no | | no phone |

# What a text may say

| decision:TemplateText | | | |
| --- | --- | --- | --- |
| template | names practice? | offers stop? | clinical words? |
| welcome | yes | yes | none |
| estimate | yes | yes | none |
| coverage-problem | yes | yes | none |
| reminder | yes | yes | none |
