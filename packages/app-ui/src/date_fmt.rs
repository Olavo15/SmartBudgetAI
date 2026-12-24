//! Nomes de mês/dia da semana em português — centralizados aqui porque
//! dashboard.rs, upcoming.rs e reports.rs reimplementavam cada um sua
//! própria tabela (ligeiramente diferentes entre si), sem nenhuma camada
//! comum de i18n/formatação de data.

pub fn weekday_full_pt(weekday: chrono::Weekday) -> &'static str {
    match weekday {
        chrono::Weekday::Mon => "Segunda",
        chrono::Weekday::Tue => "Terça",
        chrono::Weekday::Wed => "Quarta",
        chrono::Weekday::Thu => "Quinta",
        chrono::Weekday::Fri => "Sexta",
        chrono::Weekday::Sat => "Sábado",
        chrono::Weekday::Sun => "Domingo",
    }
}

pub fn weekday_short_pt(weekday: chrono::Weekday) -> &'static str {
    match weekday {
        chrono::Weekday::Mon => "seg",
        chrono::Weekday::Tue => "ter",
        chrono::Weekday::Wed => "qua",
        chrono::Weekday::Thu => "qui",
        chrono::Weekday::Fri => "sex",
        chrono::Weekday::Sat => "sáb",
        chrono::Weekday::Sun => "dom",
    }
}

const MONTHS_FULL: [&str; 12] = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto", "setembro",
    "outubro", "novembro", "dezembro",
];

const MONTHS_SHORT: [&str; 12] =
    ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];

pub fn month_full_pt(month: u32) -> &'static str {
    MONTHS_FULL[(month.saturating_sub(1) as usize).min(11)]
}

pub fn month_short_pt(month: u32) -> &'static str {
    MONTHS_SHORT[(month.saturating_sub(1) as usize).min(11)]
}
