//! Conversão entre texto digitado pelo usuário e `Decimal`, no formato
//! brasileiro de valor em reais — centralizado aqui porque cada tela com um
//! campo de valor (transactions.rs, cards.rs, planning.rs, notifications.rs)
//! chamava `Decimal::from_str` direto, que não entende vírgula decimal nem
//! ponto de milhar: `50,00` e `R$ 50` eram recusados como "Valor inválido.",
//! e `1.500` era aceito silenciosamente como **1,50** (ponto tratado como
//! separador decimal em vez de milhar).

use rust_decimal::Decimal;
use std::str::FromStr;

/// Interpreta um valor digitado em formato brasileiro (`50,00`, `1.500`,
/// `1.234,56`, `R$ 50`) ou já em formato "cru" (`10.5`, `50.00`) como aceito
/// por `Decimal::from_str`.
///
/// Regra: havendo vírgula, qualquer ponto antes dela é separador de milhar
/// (removido) e a vírgula vira o separador decimal. Sem vírgula, um ponto só
/// é tratado como separador de milhar quando TODOS os grupos depois dele têm
/// exatamente três dígitos (`1.500` -> 1500, `1.234.567` -> 1234567) — com
/// 1 ou 2 dígitos depois do último ponto (`10.5`, `50.00`), é mantido como
/// separador decimal, já que não existe separador de milhar com menos de 3
/// dígitos no grupo.
pub fn parse_brl(input: &str) -> Option<Decimal> {
    let cleaned = input.trim();
    let cleaned = cleaned.strip_prefix("R$").unwrap_or(cleaned).trim();
    if cleaned.is_empty() {
        return None;
    }

    let normalized = match cleaned.rfind(',') {
        Some(comma_index) => {
            let (integer_part, rest) = cleaned.split_at(comma_index);
            let decimal_part = &rest[1..];
            format!("{}.{}", integer_part.replace('.', ""), decimal_part)
        }
        None => {
            let groups: Vec<&str> = cleaned.split('.').collect();
            let all_thousand_groups = groups.len() > 1
                && groups[1..]
                    .iter()
                    .all(|group| group.len() == 3 && group.chars().all(|c| c.is_ascii_digit()));
            if all_thousand_groups {
                groups.concat()
            } else {
                cleaned.to_string()
            }
        }
    };

    Decimal::from_str(&normalized).ok()
}

/// Formata um `Decimal` no padrão brasileiro (`1234.5` -> `"1.234,50"`), para
/// mostrar ao usuário o valor que `parse_brl` interpretou ANTES de salvar —
/// sem essa confirmação visual, `1.500` virando 1,50 só era percebido depois,
/// olhando o histórico.
pub fn format_brl(amount: Decimal) -> String {
    let rounded = amount.round_dp(2);
    let formatted = format!("{rounded:.2}");
    let (integer_part, decimal_part) = formatted.split_once('.').unwrap_or((&formatted, "00"));

    let negative = integer_part.starts_with('-');
    let digits = integer_part.trim_start_matches('-');

    let mut grouped = String::new();
    for (count, ch) in digits.chars().rev().enumerate() {
        if count > 0 && count % 3 == 0 {
            grouped.push('.');
        }
        grouped.push(ch);
    }
    let grouped: String = grouped.chars().rev().collect();

    format!("{}{},{}", if negative { "-" } else { "" }, grouped, decimal_part)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn d(value: &str) -> Decimal {
        Decimal::from_str(value).expect("fixture de teste inválida")
    }

    #[test]
    fn parses_comma_as_decimal_separator() {
        assert_eq!(parse_brl("50,00"), Some(d("50.00")));
    }

    #[test]
    fn parses_dot_followed_by_three_digits_as_thousands_separator() {
        assert_eq!(parse_brl("1.500"), Some(d("1500")));
    }

    #[test]
    fn parses_dot_as_thousands_and_comma_as_decimal_together() {
        assert_eq!(parse_brl("1.234,56"), Some(d("1234.56")));
    }

    #[test]
    fn parses_dot_followed_by_one_digit_as_decimal_separator() {
        assert_eq!(parse_brl("10.5"), Some(d("10.5")));
    }

    #[test]
    fn parses_dot_followed_by_two_digits_as_decimal_separator() {
        assert_eq!(parse_brl("50.00"), Some(d("50.00")));
    }

    #[test]
    fn strips_currency_prefix_and_whitespace() {
        assert_eq!(parse_brl("R$ 50"), Some(d("50")));
        assert_eq!(parse_brl("  R$50,00  "), Some(d("50.00")));
    }

    #[test]
    fn rejects_empty_input() {
        assert_eq!(parse_brl(""), None);
        assert_eq!(parse_brl("   "), None);
    }

    #[test]
    fn rejects_garbage_input() {
        assert_eq!(parse_brl("abc"), None);
    }

    #[test]
    fn formats_thousands_and_decimal_comma() {
        assert_eq!(format_brl(d("1234.5")), "1.234,50");
        assert_eq!(format_brl(d("50")), "50,00");
        assert_eq!(format_brl(d("1234567.89")), "1.234.567,89");
    }

    #[test]
    fn formats_negative_amounts() {
        assert_eq!(format_brl(d("-1234.5")), "-1.234,50");
    }

    #[test]
    fn roundtrips_parse_and_format() {
        for input in ["50,00", "1.500", "1.234,56", "10.5"] {
            let parsed = parse_brl(input).expect("deveria parsear");
            let formatted = format_brl(parsed);
            let reparsed = parse_brl(&formatted).expect("deveria reparsear o próprio formato");
            assert_eq!(parsed, reparsed);
        }
    }
}
