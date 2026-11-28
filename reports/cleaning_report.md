# Cleaning report

Raw rows: **308** -> clean rows: **290** (18 removed, all kept in quarantine file)

## Diagnosis (before cleaning)
```
Shape: (308, 4)

Missing values:
date         4
county      10
customer    17
amount       7

Data types:
date        str
county      str
customer    str
amount      str

Exact duplicate rows: 8

Distinct county spellings:
county
Nakuru      28
NAKURU      25
kiambu      22
KIAMBU      22
Kiambu      19
ksm         18
nku         17
Kisumu      16
Mombassa    16
nairobi     14
Mombasa     14
msa         13
KISUMU      12
 kisumu     11
Nairobi     11
NAIROBI     11
NaN         10
MOMBASA     10
NBI         10
nrb          9
```

## Steps and decisions
| step                    | decision                                                                                      |   rows_affected |   rows_after |
|:------------------------|:----------------------------------------------------------------------------------------------|----------------:|-------------:|
| 2 standardize_county    | lowercase+strip, 6 abbreviation fixes, 0 unrecognised values set to missing                   |             210 |          308 |
| 2b standardize_customer | strip whitespace, Title Case                                                                  |             197 |          308 |
| 3 parse_amount          | strip currency text/commas, convert to float (float keeps NaN)                                |             301 |          308 |
| 3b parse_date           | parse mixed formats with dayfirst=True; failures -> NaT                                       |             304 |          308 |
| 4a missing county       | fill with 'Unknown' (sale amount still usable)                                                |              10 |          308 |
| 4b missing customer     | fill with 'Walk-in Customer'                                                                  |              17 |          308 |
| 4c missing date         | KEEP row (amount/county still valid); flagged in report only                                  |               4 |          308 |
| 4d missing amount       | DROP row (cannot analyse a sale without amount); saved to quarantine                          |               7 |          301 |
| 5 invalid amounts       | DROP amount <= 0; saved to quarantine                                                         |               3 |          298 |
| 6 duplicates            | DROP repeats on ['date', 'county', 'customer', 'amount_kes'], keep first; saved to quarantine |               8 |          290 |

## Clean county counts
```
county
Nakuru     66
Kiambu     58
Kisumu     54
Mombasa    51
Nairobi    51
Unknown    10
```
