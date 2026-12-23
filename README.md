# Cute Dog Cues and Multiple-Object Attention: An Exploratory Study

An exploratory, within-subject study asks whether emotionally salient dog cues
change performance in a multiple-object attention task inspired by the
train-routing game *Train of Thought*.

## Study rationale

The study draws on the **baby schema** (*Kindchenschema*) and the **kawaii
effect**: infant-like or cute visual features may elicit positive affect and
care-related responses. It investigates whether dog images and dog sounds
associated with a care-related response alter performance in a cognitively
demanding task. Multiple-object attention is limited, so emotionally salient
cues could either help or compete with task performance. These are theoretical
motivations, not established effects of this experiment.

## Research questions

- **H1:** Performance will be better in the emotional condition, with more
  correct trains and greater click precision. Reaction time is exploratory.
- **H2:** After an error, subsequent performance will change more after sad
  audio than after a neutral beep.
- **H0:** There will be no condition differences.

The present dataset is small and the design does not isolate the causal effect
of sound from the presence of dog stimuli. Findings should therefore be treated
as exploratory and interpreted with the study's limitations in mind.

## Procedure

1. Participants receive study information, provide informed consent, and
   complete a pre-task interview. The interview records background and
   dog-related variables and is used to assess eligibility.
2. With headphones on, participants complete a sound check and practice rounds
   until they are familiar with the task. This is intended to reduce
   performance changes due to initial familiarization; it does not prove that
   practice effects have been eliminated.
3. Each participant completes one neutral and one emotional game round. The
   order is counterbalanced: odd-numbered participants complete
   **neutral → emotional**, and even-numbered participants complete
   **emotional → neutral**.
4. Before each emotional round, participants see pictures of the dogs that may
   appear on trains during that round. The task presents multiple trains that
   must be routed to stations by clicking switches.
5. After each round, participants complete a Self-Assessment Manikin (SAM)
   rating of valence/pleasantness and arousal, plus a cuteness rating for the
   images and sounds.

## Task demonstrations

The neutral and emotional round demonstrations below show the same train-routing
interface and task mechanics. The emotional round contains the study's dog
imagery and emotional audio cues; the neutral round uses neutral task stimuli.

| Neutral round | Emotional round |
|---|---|
| ![Neutral task round](assets/neutral-round.gif) | ![Emotional task round](assets/emotional-round.gif) |

These GIFs are demonstrations of the interface and procedure. They do not
contain participant identifiers or study-recorded participant data.

## Analysis

The Python analysis code is provided under `analysis/`. It prepares event-level
tables and runs the planned paired comparisons and mixed-effects analyses. The
scripts expect the original CSV export schema, whose column names are in
Spanish. They can be run against a separately held, authorized dataset; no
participant-level data are included here.

Install the required packages:

```bash
python -m pip install -r requirements.txt
```

Run the analysis from the repository root, pointing it to a private folder
containing the authorized CSV exports:

```bash
python analysis/analyze_hypotheses.py "PATH_TO_PRIVATE_CSV_FOLDER"
```

Do not place participant data in this repository or commit generated
participant-level tables, databases, logs, or notebooks containing data.

## Publication and privacy status

This repository intentionally excludes raw CSVs, SQLite databases, derived
participant-level files, consent forms, interview records, and presentations.
Participant codes and pseudonyms do not by themselves make detailed behavioral
and interview data safe for public release.

The current consent form describes confidentiality and permits anonymous,
aggregated presentation of results at conferences. It does not clearly specify
permanent public release through a source-code repository. For that reason,
study results are not included pending confirmation from the responsible
researcher and institution that this form of dissemination is authorized.

The original game file is also withheld for now: it embeds dog photographs and
audio whose redistribution rights have not been verified. It asks for a
volunteer's name and uses a browser-local recovery backup, so it also needs a
privacy review before being redistributed. The demonstrations above show only
sanitized interface recordings; only assets with documented permission should
be added to the repository.

## Reproducibility and limitations

- The experiment uses a small sample; non-significant results do not establish
  the absence of an effect.
- In the post-error comparison, sad audio is paired with an error involving a
  dog train, while the neutral beep is paired with a train without a dog. The
  sound effect cannot be separated from the dog stimulus in this design.
- Some arrival times in older game exports are reconstructed approximations.
  The analysis records this and includes sensitivity checks where possible.

## Project status

This is a research prototype and analysis archive, not a validated clinical or
diagnostic tool. The study description and software should be updated if the
protocol or analysis changes.

## License

No license is assigned yet. Redistribution rights for embedded and external
media have not been established. Please contact the project author before
reusing this material.
