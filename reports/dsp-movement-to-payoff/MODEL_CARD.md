# Exported economic policy

The development-selected checkpoint uses the 14-contract encoder and two economic alternatives per contract and horizon. The shared encoder initially came from the archived pre-June warning model. A separate set of four conditional side heads was fitted using admissible timed touches. A movement touch is an unsigned first crossing of a frozen 5× blended volatility distance during bars 3 through H. Conditional side refers to that crossing.

```mermaid
flowchart LR
  F["Causal price, activity and missingness"] --> E["Shared contract encoder"]
  W["Frozen width and recent risk"] --> P["Four movement probabilities"]
  E --> P
  E --> S["Conditional side probabilities"]
  E --> V["Expected after-cost payoff"]
  W --> V
  P -. "Passed only in J1" .-> V
  S -. "Passed only in J1" .-> V
  V --> O["Eligible positive mean or cash"]
```

The TorchScript expects one batch of synchronous clocks. The roster follows the immutable [permanent identifiers](../dsp-movement-joint/evidence/roster.csv). The horizon order is 5, 10, 15, 30 minutes. The side order is long, short.

| Input | Shape | Definition |
|---|---|---|
| `raw` | `[batch,14,49]` | Original causal feature order. Use NaN for absent values. The exported model normalizes and adds missingness flags. |
| `eligible` | `[batch,14]` | Presence of an admissible encoded contract for local and pooled context. |
| `width` | `[batch,14,4]` | Frozen 5σ fractional price distance from the last close for each horizon. |
| `recent` | `[batch,14]` | Trailing-60-minute mean absolute one-minute log return using the sealed native receipt rules. |
| `context` | `[batch,14,8]` | Last signed one-minute return, previous signed return, signed five- and fifteen-minute sums, latest log high/low range, and mean absolute one-minute returns over 5, 15, 60 minutes. Values are in bp and shifted to the latest admissible completed minute. |
| `action` | `[batch,14,4]` | Causal action admissibility for each contract and horizon. |

The result contains mean net payoff in bp, unsigned movement probability, conditional side probability given an admissible touch, action support, and a selected flat action index or −1 for cash. The index flattens contract, horizon and direction in that order. The account unit is 100 USDC on 2,500 USDC capital. Apply account constraints and cost assumptions from the [protocol](PROTOCOL.md).

```python
import numpy as np
import torch

bundle = torch.jit.load('reports/dsp-movement-to-payoff/evidence/portable-inference.pt')
sample = np.load('.runtime/dsp-v3/movement-to-payoff/export-example.npz')
args = [torch.as_tensor(sample[key]) for key in ('raw', 'eligible', 'width', 'recent', 'context', 'action')]
with torch.inference_mode():
    payoff, movement, side, admissible, chosen = bundle(*args)
```

The archive adapter and export agree on historical estimates within the verification tolerance. The exported inference object uses causal feature tensors rather than direct market or database inputs. Market testing is retrospective and print execution is a historical proxy. [Verification receipt](evidence/verification.json) · [Original feature preparation](../dsp-per-coin-return/build_features.py)
