# The two language models in this folder

Both run on your own computer. They are stored in a compressed form (8-bit numbers), which makes them about four times smaller.

| File | Model | Used for | Licence |
|---|---|---|---|
| `meaning.onnx` | [snowflake-arctic-embed-xs](https://huggingface.co/Snowflake/snowflake-arctic-embed-xs) by Snowflake | turning text into 384 numbers that stand for its meaning | Apache 2.0 |
| `reranker.onnx` | [ms-marco-MiniLM-L6-v2](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L6-v2) by the Sentence-Transformers project, converted by [Xenova](https://huggingface.co/Xenova/ms-marco-MiniLM-L-6-v2) | scoring how well a passage answers a question | Apache 2.0 |

The `-tokenizer.json` files cut text into the word pieces each model knows. Licence text: https://www.apache.org/licenses/LICENSE-2.0
