"""Word lists for the rule-based extraction. Each entry is: name to show -> pattern to look for."""

TECHNIQUES = {
    "BERT": r"\bBERT(?:-(?:Base|Large|base|large))?\b", "RoBERTa": r"\b(?:RoBERTa|ROBERTA)\b", "BART": r"\bBART\b", "T5": r"\bT5\b",
    "GPT": r"\bGPT(?:-?\d(?:\.\d)?)?\b", "Transformer": r"\bTransformers?\b(?! package)", "Longformer": r"\b(?:Longformer|LED)\b",
    "LSTM": r"\bLSTMs?\b", "BiLSTM": r"\bBi-?LSTMs?\b|[Bb]i-?directional (?:LSTM|long short)", "GRU": r"\bGRUs?\b",
    "RNN": r"\bRNNs?\b|recurrent neural network", "CNN": r"\bCNNs?\b(?!,)|[Cc]onvolutional (?:neural )?(?:network|layer)",
    "Graph neural network": r"[Gg]raph neural network|\bGNNs?\b|\bGCNs?\b", "Attention": r"\battention (?:mechanism|function|network|weight)",
    "SVM": r"\bSVMs?\b|[Ss]upport vector machine", "Logistic regression": r"[Ll]ogistic [Rr]egression",
    "Random forest": r"[Rr]andom [Ff]orest", "Naive Bayes": r"[Nn]a[iï]ve [Bb]ayes", "Decision tree": r"[Dd]ecision [Tt]ree",
    "Gradient boosting": r"XGBoost|LightGBM|[Gg]radient [Bb]oost", "k-nearest neighbours": r"[Kk]-?[Nn]earest [Nn]eighbou?r|\bkNN\b",
    "k-means clustering": r"[Kk]-?means", "Conditional random field": r"\bCRFs?\b|[Cc]onditional random field",
    "TF-IDF": r"\b[Tt][Ff]-?[Ii][Dd][Ff]\b", "Bag of words": r"[Bb]ag[- ]of[- ]words", "n-grams": r"\b[Nn]-?grams?\b|\bunigrams?\b|\bbigrams?\b",
    "word2vec": r"\b[Ww]ord2[Vv]ec\b", "GloVe": r"\bGloVe\b", "ELMo": r"\bEL[Mm][Oo]\b", "SBERT": r"\bSBERT\b|Sentence-BERT", "SimCSE": r"\bSimCSE\b",
    "Siamese network": r"[Ss]iamese", "Triplet loss": r"[Tt]riplet (?:loss|objective|network)", "Contrastive learning": r"[Cc]ontrastive (?:learning|loss)",
    "Multi-task learning": r"[Mm]ulti-?task", "Transfer learning": r"[Tt]ransfer learning", "Fine-tuning": r"\b[Ff]ine-?tun(?:e|ed|ing)\b",
    "Pre-training": r"\b[Pp]re-?train(?:ed|ing)\b", "Reinforcement learning": r"[Rr]einforcement learning|\bREINFORCE\b",
    "Self-critical sequence training": r"[Ss]elf-critical sequence training", "Unmasking": r"\bUnmasking\b",
    "Sequence-to-sequence": r"[Ss]eq2[Ss]eq|[Ss]equence-to-?sequence", "Copy mechanism": r"[Cc]opy(?:ing)? (?:mechanism|from source)|pointer network",
    "Coverage": r"\bcoverage (?:vector|mechanism)", "Hierarchical encoder": r"[Hh]ierarchical (?:encoder|RNN|attention)",
    "Adversarial training": r"[Aa]dversarial training", "Retrieval-augmented generation": r"[Rr]etrieval-[Aa]ugmented", "Crowdsourcing": r"\b[Cc]rowd-?sourc",
    "Linguistic features": r"[Ll]inguistic features", "Style features": r"\bstyle(?:-based)? (?:features|model)|[Ss]tylometr", "Beam search": r"[Bb]eam search",
}

METRICS = {
    "Accuracy": r"\b[Aa]ccurac(?:y|ies)\b", "Precision": r"\b[Pp]recision\b", "Recall": r"\b[Rr]ecall\b",
    "Macro F1": r"\b[Mm]acro[- ]?(?:averaged )?F1?\b|\bmacF1\b", "F1": r"\bF1?(?:-?[Ss]cores?|-?[Mm]easures?)\b|\bF1\b|\bF-?1\b|\bf-measures?\b|\bF = 0|\bAnswer-F|\bFMeasure",
    "AUC": r"\bs?p?AUC\b|\bAUROC\b|area under the (?:ROC )?curve", "Pearson correlation": r"\bPearson\b", "Spearman correlation": r"\bSpearman",
    "ROUGE": r"\bROUGE(?:-\w+)?\b", "BLEU": r"\bBLEU\b", "METEOR": r"\bMETEOR\b", "BERTScore": r"\bBERTScore\b", "MAUVE": r"\bMAUVE\b",
    "Perplexity": r"\b[Pp]erplexity\b", "Kappa": r"\b[Kk]appa\b", "MRR": r"\bMRR\b|[Mm]ean [Rr]eciprocal [Rr]ank", "MAP": r"\bMAP\b|[Mm]ean [Aa]verage [Pp]recision",
    "NDCG": r"\bn?DCG\b", "Exact match": r"\b[Ee]xact [Mm]atch\b", "Word error rate": r"\bWER\b|[Ww]ord error rate", "RMSE": r"\bRMSE\b", "MAE": r"\bMAE\b|[Mm]ean absolute error",
    "IoU": r"\bIoU\b", "Human ratings": r"\b(?:plausibility|human) (?:scores?|ratings?|evaluation)\b",
}

TOOLS = {
    "PyTorch": r"\bPy[Tt]orch\b", "TensorFlow": r"\b[Tt]ensor[Ff]low\b", "Keras": r"\bKeras\b", "scikit-learn": r"\b[Ss]cikit-?[Ll]earn\b|\bsklearn\b",
    "Hugging Face Transformers": r"\bTransformers (?:package|library)|[Hh]ugging ?[Ff]ace|pytorch-transformers", "AllenNLP": r"\bAllenNLP\b",
    "spaCy": r"\bspa[Cc]y\b", "ScispaCy": r"\b[Ss]ci[Ss]pa[Cc]y\b", "NLTK": r"\bNLTK\b", "Stanford parser": r"\bStanford (?:Parser|CoreNLP|parser)\b",
    "WEKA": r"\bWEKA\b", "LIBSVM": r"\bLIBSVM\b", "LIBSHORTTEXT": r"\bL[Ii][Bb]S[Hh][Oo][Rr][Tt]T[Ee][Xx][Tt]\b", "LIWC": r"\bLIWC\b", "caret (R)": r"\bcaret\b",
    "Pandoc": r"\bPandoc\b", "BRAT": r"\bBRAT\b", "SentencePiece": r"\bSentencePiece\b", "SentEval": r"\bSentEval toolkit\b|SentEval .{0,60}toolkit", "Gensim": r"\b[Gg]ensim\b",
    "Amazon Mechanical Turk": r"Mechanical Turk|\bAMT\b", "CrowdAQ": r"\bCrowdAQ\b", "Upwork": r"\bUpwork\b", "GROBID": r"\bGROBID\b", "S2ORC parser": r"\bS2ORC parser\b",
    "OpenCV": r"\bOpenCV\b", "MATLAB": r"\bMATLAB\b", "NumPy": r"\bNumPy\b", "pandas": r"\bpandas\b", "XGBoost": r"\bXGBoost\b",
}

# Capitalised words that stand in front of "dataset" or "corpus" without being part of its name.
DATASET_STOPWORDS = """The Our This These Those Each Every Other Another New Test Training Validation Development Evaluation Data Dataset Datasets Corpus
Table Figure Section Appendix NLP NER NLI QA IE AI ML STS SOTA GPU TPU However Most Both All Given Using Experiments Results Some Several Existing Such Since
While Although Following For We In On To From By As At An A And Or Unlike Large Two Three Four One First Second Third Finally Additionally Furthermore Moreover
Chinese English German French Arabic Urdu Scientific Crowdsourced Web Statistics Statement News Post Similarly Overall Therefore Thus Hence Here There If When
Compared Comparing Human Popular Public Publicly It Its They Their Note Also""".split()
