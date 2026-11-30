// Pill box: base (part = 0) with rounded cells, and a push-on lid (part = 1) with engraved day dots.
cells = 7; cell = 20; depth = 16; part = 0;
$fn = 40;
N = max(1, round(cells));
wall = 1.6; floor_t = 1.6; clear = 0.25; skirt = 6; top_t = 1.6;
L = N * (cell + wall) + wall; W = cell + 2 * wall;
module rr(l, w, r) { offset(r = r) offset(delta = -r) square([l, w]); }
if (part == 0) {
  difference() {
    linear_extrude(floor_t + depth) rr(L, W, 3);
    for (i = [0 : N - 1]) translate([wall + i * (cell + wall), wall, floor_t]) linear_extrude(depth + 1) offset(r = 2) offset(delta = -2) square([cell, cell]);
  }
} else {
  difference() {
    linear_extrude(top_t + skirt) translate([-clear - wall, -clear - wall]) rr(L + 2 * (clear + wall), W + 2 * (clear + wall), 3 + wall);
    translate([0, 0, top_t]) linear_extrude(skirt + 1) translate([-clear, -clear]) rr(L + 2 * clear, W + 2 * clear, 3);
    for (i = [0 : N - 1], k = [0 : i]) translate([wall + i * (cell + wall) + cell / 2 + (k - i / 2) * 2.4 * (i < 4 ? 1 : 0.5),
                                               W / 2 + (i < 4 ? 0 : (k % 2 == 0 ? 1.2 : -1.2)), -0.01]) cylinder(h = 0.5, d = 1.6);
  }
}
