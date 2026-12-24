import math
from dataclasses import dataclass, field

MIN_SAMPLES_FOR_SUGGESTION = 5

# A19: multiplicador de Laplace para a suavização de P(token|categoria) —
# sem ele, um token nunca visto numa categoria zeraria a probabilidade
# inteira dessa categoria (produto por zero), mesmo que todos os OUTROS
# tokens da frase apontem fortemente para ela.
_SMOOTHING_ALPHA = 1.0


def normalize_description(text: str) -> str:
    return " ".join(text.strip().lower().split())


@dataclass
class IncrementalCategorizer:
    """Naive Bayes multinomial incremental (bag-of-words sobre a descrição),
    reimplementado aqui com estado 100% feito de `dict`/`int` — e por isso
    serializável em JSON puro, em vez de `pickle` (ver CategorizationModel.
    state): um `pickle.loads` sobre bytes vindos do banco executa qualquer
    código que estiver dentro desses bytes — quem conseguisse escrever
    nessa tabela (outra falha, um restore malicioso, acesso direto ao
    banco) ganhava execução de código no servidor. JSON não tem esse
    problema: é só dado, nunca código."""

    class_counts: dict[str, int] = field(default_factory=dict)
    token_counts: dict[str, dict[str, int]] = field(default_factory=dict)

    def learn_one(self, description: str, category_id: str) -> None:
        self.class_counts[category_id] = self.class_counts.get(category_id, 0) + 1
        tokens_for_category = self.token_counts.setdefault(category_id, {})
        for token in description.split():
            tokens_for_category[token] = tokens_for_category.get(token, 0) + 1

    def predict_proba_one(self, description: str) -> dict[str, float]:
        if not self.class_counts:
            return {}

        tokens = description.split()
        vocabulary: set[str] = set()
        for tokens_for_category in self.token_counts.values():
            vocabulary.update(tokens_for_category)
        vocabulary_size = max(len(vocabulary), 1)
        total_documents = sum(self.class_counts.values())

        log_scores: dict[str, float] = {}
        for category_id, document_count in self.class_counts.items():
            tokens_for_category = self.token_counts.get(category_id, {})
            tokens_total = sum(tokens_for_category.values())
            log_score = math.log(document_count / total_documents)
            for token in tokens:
                token_count = tokens_for_category.get(token, 0)
                log_score += math.log(
                    (token_count + _SMOOTHING_ALPHA) / (tokens_total + _SMOOTHING_ALPHA * vocabulary_size)
                )
            log_scores[category_id] = log_score

        # Normaliza via softmax (log_scores são só proporcionais ao
        # log-posterior, não probabilidades em si) — subtrai o máximo antes
        # de exponenciar por estabilidade numérica.
        max_log_score = max(log_scores.values())
        exp_scores = {category_id: math.exp(score - max_log_score) for category_id, score in log_scores.items()}
        total = sum(exp_scores.values())
        return {category_id: value / total for category_id, value in exp_scores.items()}

    def to_state(self) -> dict:
        return {"class_counts": self.class_counts, "token_counts": self.token_counts}

    @classmethod
    def from_state(cls, state: dict) -> "IncrementalCategorizer":
        return cls(
            class_counts=dict(state.get("class_counts", {})),
            token_counts={
                category_id: dict(tokens) for category_id, tokens in state.get("token_counts", {}).items()
            },
        )
