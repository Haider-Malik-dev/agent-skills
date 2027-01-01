---
name: score-retrieval
description: Measure how well a search or RAG retriever finds the right passages, with hit rate, recall, MRR and nDCG, and test whether a change really improved it. Use this whenever someone changes chunking, embeddings, hybrid search, reranking or top-k, asks why a RAG system gives wrong answers, wants to compare two retrievers, or says retrieval "feels better" without a measurement.
---

# Score retrieval

When a RAG system answers badly, first find out whether the right passage reached the model at
all. If it did not, no prompt will fix the answer. This skill scores the search step on its own.

## Steps

1. **Get a question set.** Look for an existing one before writing one. Each line of
   `questions.jsonl` needs an id and the passages that answer it:

   ```json
   {"id": "q1", "question": "How long do I have to report a theft?", "relevant": ["policy.pdf#12"]}
   ```

   When you have to write questions, word them the way a user would, not the way the document
   does. Questions copied from the passage reward keyword overlap and make every retriever look
   good. Take real ones from logs or support tickets when the user can share them. Tell the user
   which questions you wrote yourself.
2. **Choose ids that survive a change in chunking.** If the experiment changes chunk size, chunk
   numbers stop matching. Use the source and page instead, or map each chunk back to them.
3. **Save a run** for each retriever, best result first:

   ```json
   {"id": "q1", "results": ["policy.pdf#12", "faq.md#3"]}
   ```

4. **Score it**, against the current system as the baseline:

   ```bash
   python <skill folder>/scripts/score_retrieval.py questions.jsonl new.jsonl --baseline old.jsonl
   ```

5. **Read the misses.** The script prints the questions with no relevant passage in the top 10.
   Open several and sort them by cause: the passage was split badly, the wording differs, the
   document was never indexed, or the label is wrong. That list says what to try next.

## Interpreting the scores

- `hit@k` asks whether at least one relevant passage is in the top k. For RAG, use the k that is
  really sent to the model.
- `recall@k` matters when an answer needs several passages.
- `mrr@10` rewards putting the first relevant passage near the top.
- The baseline comparison prints a 95% interval for the difference. If it contains 0, the data
  does not show an improvement. Say that, instead of quoting the higher number.
- When fewer than six questions changed, the script says so instead of calling the difference clear,
  whatever the interval says. That few can all go the same way by chance. Collect more questions.
- A question that a run or the baseline skipped counts as a miss, and the script says how many there
  were. If the baseline skipped some, the improvement looks larger than it is: complete that run first.
- With 30 questions, one question moves `hit@1` by 0.033. Collect more before choosing between
  systems that differ by one or two.

Do not tune chunk size, weights and thresholds on the questions you report. Keep part of the set
aside, and score it once at the end.
