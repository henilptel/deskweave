// SPDX-License-Identifier: GPL-3.0-only

//! What the two captures of Wayland report.

use super::receiver::Edge;

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Input {
    Motion(f64, f64),
    Button(u16, bool),
    Scroll(f64, f64),
    /// In 120ths of a step.
    Wheel(i32, i32),
    Key(u16, bool),
    /// The bits that are held, of xkb's usual keymaps.
    Modifiers(u32),
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Seen {
    Begin(Edge),
    Input(Input),
    /// From a capture that was given back a moment ago.
    Late(Input),
    /// The pointer left the edge before anything was taken (layer-shell).
    Gone,
    /// The desktop took the input back.
    Lost,
}

/// x, y, width, height.
pub type Rect = (i32, i32, i32, i32);

/// The parts of the screens at this edge that have no other screen behind them: the coordinate of
/// the edge, and from where to where.
pub fn outer(screens: &[Rect], edge: Edge) -> Vec<(i32, i32, i32)> {
    let side = |&(x, y, w, h): &Rect, far: bool| match edge {
        Edge::Left | Edge::Right => (if far { x + w } else { x }, y, y + h),
        Edge::Top | Edge::Bottom => (if far { y + h } else { y }, x, x + w),
    };
    let far = matches!(edge, Edge::Right | Edge::Bottom);
    let mut parts = Vec::new();
    for screen in screens {
        let (at, from, to) = side(screen, far);
        let mut free = vec![(from, to)];
        for (_, a, b) in screens.iter().map(|s| side(s, !far)).filter(|s| s.0 == at) {
            let cut = |(from, to): (i32, i32)| [(from, to.min(a)), (from.max(b), to)];
            free = free
                .into_iter()
                .flat_map(cut)
                .filter(|(a, b)| a < b)
                .collect();
        }
        parts.extend(free.into_iter().map(|(a, b)| (at, a, b)));
    }
    parts
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_what_has_no_screen_behind_it_is_an_edge() {
        let screens = [(0, 0, 1920, 1080), (1920, 200, 1280, 720)];
        let right = [(1920, 0, 200), (1920, 920, 1080), (3200, 200, 920)];
        assert_eq!(outer(&screens, Edge::Right), right);
        assert_eq!(outer(&screens, Edge::Left), [(0, 0, 1080)]);
        assert_eq!(
            outer(&screens, Edge::Top),
            [(0, 0, 1920), (200, 1920, 3200)]
        );
    }
}
