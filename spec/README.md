# spec

The target specification and its decision records. Their current status is `proposed`.

- [`target-spec.md`](target-spec.md) is the README's target table, with a test
  condition and the file or CI step that scores it for every row.
- [`decision-records/DR-0001-target-spec.md`](decision-records/DR-0001-target-spec.md)
  records the decisions already taken in the tree that the target rows rest on.
- [DR-0002](decision-records/DR-0002-ihp-processes.md) records the process
  data and verification decisions for SG13G2 and SG13CMOS5L in issue #68.

The original target specification and DR-0001 were drafted in issue #20. The README's
table summarises `target-spec.md`, and `tests/test_target_spec.py` fails when the two diverge.

A record becomes ratified only as the README's "Target specification" section
describes: through the reviews of the pull request that carries it and the
operator's ratification. Until then nothing in this directory is a ratified
requirement.
