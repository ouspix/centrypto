# Historical movement detection from one-minute candles

**Checking each minute caught 1,864 distinct moves at least 60 seconds early, versus 977 when the same model checked every five minutes.** The faster arm issued 35.36 alerts and 15.81 verified no-reference-crossing alarms per day. The five-minute arm issued 30.39 and 8.97, respectively. Around nine verified false alarms per day, two predeclared settings yielded **1,027 versus 977** observed catches. The result supports faster polling for confirmation. The warning advantage at comparable false-alarm burden remains uncertain. [Scorecard](evidence/scorecard.csv) · [Frozen protocol](PROTOCOL.md)

## Comparison

Both heads use native one-minute candles from 14 Hyperliquid contracts. The cadence comparison uses the same fitted price/activity head and the same **145,186** previously registered movement episodes. The window is still five minutes from the decision origin so there is time to warn at least 60 seconds before crossing. The fixed reference makes the number of moves directly comparable across clocks. A faster decision can look into a later part of the same or following reference window. All dates remain retrospective, with the original December 1, 2026 07:40 UTC cutoff. [Original movement catalog](../dsp-movement-detection/README.md#what-counts-as-one-movement)

A decision uses the preceding minute only when the close was available by the one-second decision allowance, with the same timing check for earlier feature inputs. Timely consecutive native closes supplied **3,311,405 of 3,394,585** mature evaluation contract-minutes. Both models used the same 180,000 fitting observations, sampled before April. Each primary arm was calibrated to exactly **858 April alerts**, 10% of the number of common five-minute slots. Every decision can issue at most one alert across the 14 contracts, and each movement can receive one catch. [Coverage and calibration](evidence/coverage.csv) · [Calibration cuts](evidence/calibration.csv)

| Primary arm | Alerts/day | Verified false alarms/day | Early catches | Catches/100 alerts | Recall |
|---|---:|---:|---:|---:|---:|
| Same model, five-minute checkpoints | 30.39 | 8.97 | 977 | 17.47 | 0.673% |
| Same model, one-minute checkpoints | 35.36 | 15.81 | **1,864** | **28.65** | **1.284%** |
| Recent one-minute volatility rank | 81.24 | 30.15 | 504 | 3.37 | 0.347% |
| One-minute head plus energy and envelopes | 40.60 | 18.71 | 2,239 | 29.97 | 1.542% |

A verified false alarm has no plausible first reference crossing in its five-minute window. Duplicates, late alerts and uncertain timings are counted separately. Across the two primary cadence arms, 120 moves were caught by both. The one-minute arm warned earlier on 33 and warned at the same time on 87. The median extra lead among shared catches was zero. Both arms had a median lead interval of **179–239 seconds** on their respective catches. The additional observations mainly changed which moves the model caught. The one-minute arm gained 1,116 catches during the high-volatility group and lost 229 in the quieter group. [Shared episodes](evidence/shared-episodes.csv) · [Quiet, volatile and burst slices](evidence/episode-slices.csv) · [Per contract](evidence/per-contract.csv)

![Recall versus false alarms at each cadence](evidence/minute-recall.png)

## Uncertainty and misses

The 1-minute head missed **143,322** observed starts and logged **800 duplicates** and **934 unresolved warning timings or outcomes** at its primary setting. The observed one-minute advantage was **+4.82 distinct catches per day**, with a synchronized seven-day interval of **+3.02 to +6.64**. Its verified false alarm increase was **+6.84 per day**, with an interval of **+2.92 to +10.44**.

Conservative early-catch bounds were **1,864–2,496** for one-minute checkpoints and **977–2,943** for five-minute checkpoints. The separate calendar resampling interval describes observed variation. The broader missing-outcome and timing bounds can reverse the apparent advantage. The descriptive comparison closer to equal observed false alarms gave 1,027 catches at **8.52** false alarms per day for the one-minute 5% setting and 977 at **8.97** for the five-minute 10% setting. An independent archive would be needed to establish that small difference at comparable burden. [Full warning results and bounds](evidence/scorecard.csv) · [Synchronized intervals](evidence/paired-blocks.csv)

Adding multiscale energy and envelopes increased observed catches by **375** at the primary cut, along with **5.24 more alerts and 2.90 more verified false alarms per day**. The simpler head's feasible catch range overlaps the multiscale head's. The one-minute experiment does not establish a multiscale advantage at equal workload.

## Confirmation on the same recorded movements

The same historical close-confirmation attempts, observed on periodic clocks, confirmed **133,819 distinct episodes** at either cadence inside the original availability deadline. Polling every minute had a **1–61 second** median delay interval from the reference crossing. Polling every five minutes had a **181–241 second** median delay interval. Zero verified no-crossing alarms occurred at either cadence. That is largely structural because the close must already have reached the same barrier. The polling comparison measures elapsed time under the archived observation clocks, with the original close-time assumptions where no genuine receipt was available. [Confirmation timing](evidence/confirmation-cadence.csv)

## Historical examples

All timestamps are UTC. On June 4, LIT first crossed between **17:08:00 and 17:08:59.999**. The one-minute arm warned at **17:04:01**, a minute earlier than the five-minute arm. On June 1, the one-minute arm was the only one to warn on VVV at **05:34:01**, ahead of the crossing in the **05:37** minute. Both missed BTC's crossing in the **04:02** minute that day. A ZEC warning at **04:33:01** was a verified no-reference-crossing alarm. [Archived example records](evidence/examples.csv)

## Reproduction and recovery

The replay uses the [native input and frozen catalog digests](evidence/input-verification.json). The original [movement-study recovery guide](../dsp-movement-detection/RECOVERY.md) locates those files. Run from the repository root with the established scientific environments or supply matching interpreters through `CENTRYPTO_DSP_PYTHON` and `CENTRYPTO_PLOT_PYTHON`.

~~~bash
bash reports/dsp-movement-detection-1m/run.sh
~~~

The verified runtime archive is **G:\Backup\Centrypto-DSP-movement-detection-1m-20261206\runtime.tar**. It includes all prediction and alert keys, the matched episode ledger and per-calendar-day counts. Restore from the repository root into an empty copy of the output directory.

~~~bash
arc=/mnt/g/Backup/Centrypto-DSP-movement-detection-1m-20261206
(cd "$arc" && sha256sum -c SHA256SUMS)
tar -xf "$arc/runtime.tar" --keep-old-files
~~~

[Artifact manifest](ARTIFACTS.json) · [Regression and ledger verification](evidence/verification.txt)
