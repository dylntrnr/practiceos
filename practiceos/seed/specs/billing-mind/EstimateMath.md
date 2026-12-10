{
  "type": "test",
  "job": "billing-mind",
  "status": "draft",
  "observed": "seed example, not observed: replace with cases from your own front desk and EOBs"
}
# Estimate math

What the front desk quotes today, as examples. Every amount here should match what the practice would have
told the patient, checked against the EOB when it came back. All rows are synthetic.

| decision:Estimate | | | | | | | | | | |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| # case | payer | active | copay | coinsurance | deductible left | cpts | total? | insurance part? | self pay part? | held? |
| Medicare glaucoma follow-up, deductible met | Medicare | yes | 0 | 0.2 | 0 | 92012;92083;92133 | 37.20 | 37.20 | 0 | no |
| Medicare new patient exam: refraction is self-pay | Medicare | yes | 0 | 0.2 | 0 | 92004;92015 | 75.00 | 30.00 | 45.00 | no |
| BCBS copay visit, test goes to deductible | Blue Cross Blue Shield of Texas | yes | 60 | 0.2 | 1840 | 92014;92250 | 120.00 | 120.00 | 0 | no |
| Coverage inactive: self-pay prices, held for a person | Aetna | no | | | | 92004;92015 | 225.00 | 0 | 225.00 | yes |
| A payer with no contracted rate is held, not guessed | Cigna | yes | 40 | 0.2 | 0 | 92014 | | | | yes |

| decision:VisitCodes | |
| --- | --- |
| visit | cpts? |
| glaucoma follow-up | 92012;92083;92133 |
| diabetic eye exam | 92014;92250 |
