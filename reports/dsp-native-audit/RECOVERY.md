# Recovery and reproduction

The repository is in the **Centrypto-Recovery** WSL distribution at `/srv/centrypto-checkpoint` on the **F:** WSL disk. Restore the original market, labels, frozen forecasts, HAR, and historical Binance archives using the [previous recovery instructions](../dsp-binance-parity/RECOVERY.md). The [input manifest](INPUTS.json) records the digests of the files this study reads. Additional Binance donors are also checked by the previous parity loader against their archived provider digests.

The new working runtime is `.runtime/dsp-v3/dsp-native-audit/`. The verified second copy on **G:\Backup\Centrypto-DSP-native-audit-20261204** contains repository-relative paths and the pinned model weights. [Runtime manifest](ARTIFACTS.json)

~~~bash
sha256sum /mnt/g/Backup/Centrypto-DSP-native-audit-20261204/runtime.tar
tar -xf /mnt/g/Backup/Centrypto-DSP-native-audit-20261204/runtime.tar
~~~

Compare the outer SHA-256 to the manifest before extraction. No market endpoints or services are used by the experiments. To replay Chronos-2, install the pinned Python dependencies into the isolated import path. The prior foundation environment supplies PyTorch, Hugging Face Hub and Safetensors. The study also uses the scientific packages in the original CUDA environment.

~~~bash
r=.runtime/dsp-v3/dsp-native-audit
.runtime/dsp-v3/zip-extension/foundation-env/bin/python -m pip install   --target "$r/chronos/site" --no-deps   'chronos-forecasting==2.3.2' 'transformers==4.57.6' 'tokenizers==0.22.2'   'einops==0.8.2' 'accelerate==1.12.0'
bash reports/dsp-native-audit/run.sh
~~~

The Chronos program reuses existing scoped prediction tapes if present. To rerun inference from weights, use a checkout or runtime copy without those three saved Chronos prediction Parquets. The registered run used BF16 on a 16 GiB RTX 4080. CPU fallback uses FP32 and can change low-order values and runtime. All other experiments ran on CPU. For a numerical check without model refits or synthetic outages, run the archived inputs with `.runtime/dsp-v3/full-history/cuda-venv/bin/python -B reports/dsp-native-audit/verify_audit.py`.
