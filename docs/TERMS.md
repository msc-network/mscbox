# mscbox Terms & License

Version 1.2 — effective 20 December 2026. The canonical, styled version lives at
<https://mscbox.com/terms.html>; this file is the plain-text copy kept in the repository.
Each published version is preserved as an immutable snapshot (this release:
<https://mscbox.com/terms/v1.2.html>). Model, bundled-component and dependency notices are
listed in [THIRD_PARTY_NOTICES.md](../THIRD_PARTY_NOTICES.md) at the repository root.

In plain terms: the software is yours to use freely, under an MIT license, as-is and with no
promises attached. What you feed it and what you do with the music that comes out is entirely
your business — including sorting out whether that music is anyone else's.

## 1. The software, and how these terms relate to the MIT licence

mscbox is open-source software released under the MIT license (Copyright © 2026 Cromon Ltd).
You may use, copy, modify, merge, publish, distribute, sublicense and sell copies of it,
subject to the MIT license terms reproduced in the repository's LICENSE file. These terms are
supplementary notices and conditions of use; they do not retract or narrow the rights MIT
grants you in the source code itself. Where these terms impose additional contractual
obligations (for example sections 7 and 9), those apply to the extent enforceable in your
jurisdiction, and where you have expressly accepted them.

## 2. Provided "as-is", no support

The software is provided **"as is", without warranty of any kind**, express or implied,
including but not limited to the warranties of merchantability, fitness for a particular
purpose and non-infringement. The authors and copyright holders accept no support obligation —
issues, features and fixes are best-effort and community-driven. You assume the cost of all
necessary servicing, repair or correction.

## 3. Limitation of liability

To the maximum extent permitted by law, the authors and copyright holders shall not be liable
for any claim, damages or other liability — whether in action of contract, tort or otherwise —
arising from, out of or in connection with the software or its use. This includes, without
limitation: loss or corruption of audio files, datasets and trained adapters; hardware wear,
damage and excessive resource consumption; electricity, hosting and compute costs; loss of
income, royalties or business opportunities; copyright claims and distribution takedowns
relating to your material or outputs; incompatibility with future drivers or dependencies; and
security vulnerabilities in third-party components.

Nothing in these terms excludes or limits liability for death or personal injury caused by
negligence, for fraud or fraudulent misrepresentation, or for any other liability that cannot
lawfully be excluded or limited. Nothing affects your statutory rights as a consumer where
applicable.

## 4. Your music, your responsibility

mscbox runs entirely on your hardware with your files. You are solely responsible for the audio
you load into it — recordings, unfinished sketches, loops and stems — and for holding whatever
rights are needed to use that material, including for fine-tuning: ownership or licences in
**master recordings**, underlying **musical compositions**, any **performers' rights**, and
applicable **voice and likeness rights**. mscbox claims no ownership of your input audio, the
adapters you train from it, or the files it writes to your disk.

## 5. Copyright & generated audio

mscbox is a general-purpose tool intended for lawful music creation, research and
experimentation. **Cromon Ltd does not authorise, encourage or endorse copyright infringement**
or the unauthorised reproduction of protected works — the project simply provides an instrument
and leaves judgment to the player.

The project makes no representation that generated output is original, non-infringing, or free
of similarity to your training material or to anything the underlying base model absorbed during
its own training. Generated audio may resemble existing recordings — styles, riffs, textures and
"sounds-like" territory. **Cromon does not undertake copyright clearance** and does not certify
generated music as safe for release: whether output is original, derivative or infringing depends
on the law of your jurisdiction and on the facts of each use, and that call is yours to make
before releasing, distributing, performing or selling anything you generate.

## 6. Third-party models & licences — read this if you plan to sell music made with mscbox

The MIT license covers mscbox's own source code only. Components it downloads carry their own
terms, and at least one of them is **not** permissive:

| Component | Licence | Commercial use |
|---|---|---|
| mscbox source code | MIT | Permitted |
| MusicGen model weights (`facebook/musicgen-small`, `facebook/musicgen-medium`) | **CC-BY-NC 4.0** | Non-commercial only |
| AudioCraft library (MIT), captioning model (`laion/clap-htsat-fused`, Apache-2.0), PyTorch, transformers and others | MIT / Apache-2.0 / BSD as noted in THIRD_PARTY_NOTICES.md | Permitted per those licences |
| Fine-tuned adapters you train | Depends on upstream rights | Requires your own assessment |
| Generated audio | Depends on the circumstances above and applicable law | Not automatically cleared for commercial use |

In particular: **the MIT licence applicable to mscbox does not grant commercial usage rights in
the MusicGen weights.** Where mscbox downloads or uses third-party models, those models remain
subject to their respective licences. Users must independently establish that their intended use
of third-party models, fine-tuned weights, adapters and generated outputs is permitted under the
applicable licences and laws — for commercial releases of music made with mscbox's default
checkpoints, that assessment is on you (and may require a separately licensed model).

## 7. Indemnity

You agree that you are responsible for your use of the software and its outputs, and that you
will defend, indemnify and hold harmless the authors and copyright holders from third-party
claims, losses or liabilities arising **only** from: (a) your unlawful conduct in connection
with the software; (b) your infringement of third-party rights — including the audio material
you choose to train on, the audio you generate, release or distribute using mscbox, and your
redistribution of the software; and (c) your material breach of these terms as expressly
accepted. You are not required to indemnify the authors for claims attributable to their own
acts, negligence or wrongdoing — including defects in the software's code itself. Put simply:
claims about *your* music are yours; the project answers for the code.

## 8. No affiliation

mscbox is made by Cromon Ltd and is not affiliated with, endorsed by, or sponsored by Meta,
Hugging Face, or any other model, framework or platform provider whose names, products or marks
may appear in the software (for identification only). "MusicGen" refers to Meta's research
model; references are descriptive, not a claim of association.

## 9. Governing law & jurisdiction

These terms are governed by the laws of **England and Wales**, without regard to conflict-of-law
rules, and the courts of England and Wales have exclusive jurisdiction — subject in each case to
any mandatory consumer-protection rules and forum rights of the country where you live.

## 10. Severability

If any provision of these terms is held unenforceable, it shall be modified to the minimum extent
necessary to make it enforceable (or severed if modification is not possible), and the remaining
provisions continue in full force.

## 11. Updates & versions

Each release of mscbox carries the version of these terms in effect at that time (also viewable
inside the app under Settings). A superseded version continues to apply to earlier releases; a
new version applies from the release that introduces it, and acceptance is **explicit**: when you
first run a release whose terms differ from those you last accepted, the application presents the
applicable terms and asks for your affirmative acceptance ("Accept & continue") before use. Your
acceptance records which version you accepted; no term changes by continued use alone. The current
text is always published at <https://mscbox.com/terms.html>, each version is preserved as an
immutable copy (this release: <https://mscbox.com/terms/v1.2.html>), and the plain-text copy lives
in this repository.

## 12. Company & contact

**Cromon Ltd** — registered in England and Wales (company number: 09778508). Contact for legal,
copyright and security matters,
and for general questions, bugs and features: open a discussion or issue on
[GitHub](https://github.com/msc-network/mscbox) (security reports via the repository's private
vulnerability reporting — see [SECURITY.md](SECURITY.md)). All channels are best-effort, with no
obligation to respond.

---

*These terms describe mscbox as a locally operated tool by default: your audio is processed on
your own machine, and Cromon distributes the application — not the third-party model weights,
which you download directly from their providers under their own licences. If you choose to
enable remote access (for example by binding the server with `--host` or publishing Docker
ports), audio files and API traffic may then traverse your network under whatever security
configuration you set up.*