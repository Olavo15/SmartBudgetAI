import pickle

import pytest

from app.modules.categorization.domain import IncrementalCategorizer, normalize_description
from app.modules.categorization.models import CategorizationModel


def test_state_round_trips_through_plain_json_types():
    """Regressão A19: o estado precisa ser feito só de dict/str/int — nada
    de objetos Python arbitrários — para nunca mais depender de `pickle`
    para persistir/recuperar o modelo."""
    model = IncrementalCategorizer()
    model.learn_one("mercado extra compras", "categoria-a")
    model.learn_one("posto gasolina", "categoria-b")

    state = model.to_state()

    import json

    reparsed = json.loads(json.dumps(state))
    restored = IncrementalCategorizer.from_state(reparsed)
    assert restored.class_counts == model.class_counts
    assert restored.token_counts == model.token_counts


def test_predicts_the_category_with_more_matching_learned_tokens():
    model = IncrementalCategorizer()
    for _ in range(5):
        model.learn_one(normalize_description("Mercado Extra compras do mes"), "mercado")
    for _ in range(5):
        model.learn_one(normalize_description("Posto Ipiranga gasolina"), "transporte")

    probabilities = model.predict_proba_one(normalize_description("Mercado Extra compras do mes"))

    assert probabilities["mercado"] > probabilities["transporte"]
    assert pytest.approx(sum(probabilities.values()), rel=1e-9) == 1.0


def test_unseen_category_description_still_returns_a_valid_distribution():
    model = IncrementalCategorizer()
    model.learn_one("algo totalmente diferente", "categoria-a")

    probabilities = model.predict_proba_one("token nunca visto antes")

    assert probabilities == {"categoria-a": 1.0}


def test_no_training_data_returns_empty_distribution():
    model = IncrementalCategorizer()
    assert model.predict_proba_one("qualquer coisa") == {}


def test_categorization_model_state_column_never_stores_a_pickle_blob():
    """Regressão A19: `CategorizationModel.state` precisa aceitar um dict
    (JSON) — se alguém reintroduzir bytes de pickle aqui, isso já quebra a
    construção do modelo antes mesmo de chegar ao banco."""
    model = CategorizationModel(state={"class_counts": {}, "token_counts": {}}, sample_count=0)
    assert isinstance(model.state, dict)
    with pytest.raises(Exception):
        pickle.loads(model.state)  # type: ignore[arg-type]
