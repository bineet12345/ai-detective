# Fine-tuning results

| Correct answers           | small model, untrained | small model, tuned | large model (120B, API) |
|---------------------------|------------------------|--------------------|-------------------------|
| Hand-written questions    | 7/18                   | 16/18              | 18/18                   |
| Trained types, new values | 12/50                  | 50/50              | -                       |
| Types never trained on    | 8/64                   | 24/64              | -                       |
| SQL that failed to run    | 61                     | 14                 | -                       |

model: Qwen/Qwen2.5-Coder-1.5B-Instruct, method: LoRA, rank 16, training examples: 1940, epochs: 2, trained numbers: 1.2%, minutes: 51, unseen loss: 0.425 to 0.000
