# Clinical Data Platform: design, limits and AI log

**Answer: 66 patients.** A separate script that shares no code with the pipeline also gets 66. Common misreadings give 70 (same-day tests) or 68 (exactly 5.7). We can say so only because the patients are synthetic: our own system refuses the 68, since the gap describes 2 people.

## Design
Python and DuckDB. Rows load as text, so one bad value cannot stop a run. Each row is kept, fixed or rejected with a reason, and rows read must equal rows kept plus removed. Of 1,891,032 rows, 1,249 were removed, all exact repeats.

What we found in the data:
- **Mislabelled units.** 12,773 globulin results say g/L, but values of 2 to 3.5 only make sense as g/dL. We fixed the label, not the number.
- **ECG traces identify people.** All 2,144 are unique, so we withhold them.
- **70 prescriptions stop before they start.** We blank the stop date and keep the row.
- **Dates and blanks.** Calendar dates stay as written. A blank stop means ongoing.

**Privacy.** IDs use a keyed hash (HMAC): stable, but not reversible without the key. Birth dates are dropped after working out age at each event. Each patient's dates shift by a fixed 1 to 365 days. Age is computed first, because leap years could move someone across their 18th birthday.

**Our own feature: a leak scanner.** Privacy code can fail silently, so a separate step searches every output for original names, addresses and ID numbers, and allows only approved columns. One problem and nothing is published. The idea comes from tools that block code containing passwords.

## Several queries that reveal one person
We went further than a written answer. The system remembers every group it has shown and refuses a new one that differs by 1 to 9 patients. It still cannot catch three or more counts combined, and it forgets on restart. Real use needs sign-in, a permanent history, and random noise with a query budget.

## Limits and what we left out
- No sign-in, so it runs only on your own computer. The database holds rows per event and must stay private.
- The leak scanner cannot spot a rare combination of facts.
- Unknown units are rejected, not guessed.
- 2,222 records dated after death are kept and counted.
- No "exclude" filters, because they make singling someone out easier.

## AI log
**Used for:** Claude was used to compare the problems, plan, inspect the data, and helping me write the code, tests, web page and first draft of this page.

**What it got wrong:**
- A list of payer IDs was not de-duplicated, so the first full run hung. Timing each step found it.
- Its "blank" words included "none" and "na", which can be real lab results.
- The first version answered both 66 and 68, which together expose 2 people. This led to the overlap check.

**Changed or rejected:** copying bad rows into the rejection log (it would leak names), and listing patient counts in the menus (they would skip the privacy checks).
