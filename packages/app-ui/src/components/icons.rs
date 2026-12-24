use dioxus::prelude::*;

#[component]
pub fn IconMail() -> Element {
    rsx! {
        svg {
            view_box: "0 0 24 24", width: "18", height: "18", fill: "none",
            stroke: "currentColor", stroke_width: "1.8", stroke_linecap: "round", stroke_linejoin: "round",
            rect { x: "3", y: "5", width: "18", height: "14", rx: "2" }
            path { d: "M3 7l9 6 9-6" }
        }
    }
}

#[component]
pub fn IconLock() -> Element {
    rsx! {
        svg {
            view_box: "0 0 24 24", width: "18", height: "18", fill: "none",
            stroke: "currentColor", stroke_width: "1.8", stroke_linecap: "round", stroke_linejoin: "round",
            rect { x: "4", y: "10", width: "16", height: "10", rx: "2" }
            path { d: "M7 10V7a5 5 0 0 1 10 0v3" }
        }
    }
}

#[component]
pub fn IconPerson() -> Element {
    rsx! {
        svg {
            view_box: "0 0 24 24", width: "18", height: "18", fill: "none",
            stroke: "currentColor", stroke_width: "1.8", stroke_linecap: "round", stroke_linejoin: "round",
            circle { cx: "12", cy: "8", r: "4" }
            path { d: "M4 21c0-4 3.5-7 8-7s8 3 8 7" }
        }
    }
}

#[component]
pub fn IconPersonPlus() -> Element {
    rsx! {
        svg {
            view_box: "0 0 24 24", width: "18", height: "18", fill: "none",
            stroke: "currentColor", stroke_width: "1.8", stroke_linecap: "round", stroke_linejoin: "round",
            circle { cx: "9", cy: "8", r: "4" }
            path { d: "M2 21c0-4 3-7 7-7s7 3 7 7" }
            path { d: "M19 8v6M16 11h6" }
        }
    }
}

#[component]
pub fn IconEye(open: bool) -> Element {
    if open {
        rsx! {
            svg {
                view_box: "0 0 24 24", width: "18", height: "18", fill: "none",
                stroke: "currentColor", stroke_width: "1.8", stroke_linecap: "round", stroke_linejoin: "round",
                path { d: "M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7Z" }
                circle { cx: "12", cy: "12", r: "3" }
            }
        }
    } else {
        rsx! {
            svg {
                view_box: "0 0 24 24", width: "18", height: "18", fill: "none",
                stroke: "currentColor", stroke_width: "1.8", stroke_linecap: "round", stroke_linejoin: "round",
                path { d: "M3 3l18 18" }
                path { d: "M10.6 5.2A11.6 11.6 0 0 1 12 5c7 0 11 7 11 7a18.3 18.3 0 0 1-3.2 4" }
                path { d: "M6.6 6.6C3.7 8.5 1 12 1 12s4 7 11 7a10.6 10.6 0 0 0 5.1-1.3" }
                path { d: "M9.5 9.5a3 3 0 0 0 4.2 4.2" }
            }
        }
    }
}

#[component]
pub fn IconCheck() -> Element {
    rsx! {
        svg {
            view_box: "0 0 24 24", width: "16", height: "16", fill: "none",
            stroke: "currentColor", stroke_width: "2.4", stroke_linecap: "round", stroke_linejoin: "round",
            path { d: "M4 12l5 5L20 6" }
        }
    }
}

#[component]
pub fn IconArrowRight() -> Element {
    rsx! {
        svg {
            view_box: "0 0 24 24", width: "18", height: "18", fill: "none",
            stroke: "currentColor", stroke_width: "2", stroke_linecap: "round", stroke_linejoin: "round",
            path { d: "M5 12h14M13 6l6 6-6 6" }
        }
    }
}

#[component]
pub fn LogoMark() -> Element {
    rsx! {
        svg { view_box: "0 0 24 24", width: "28", height: "28",
            rect { x: "3", y: "13", width: "4", height: "8", rx: "1", fill: "#1fd88f", opacity: "0.55" }
            rect { x: "10", y: "8", width: "4", height: "13", rx: "1", fill: "#1fd88f", opacity: "0.8" }
            rect { x: "17", y: "3", width: "4", height: "18", rx: "1", fill: "#1fd88f" }
        }
    }
}
