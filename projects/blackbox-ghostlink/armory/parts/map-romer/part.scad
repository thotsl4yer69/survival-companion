// Romer card: engraved ticks along two edges at two opposite square corners.
thickness = 2;
$fn = 24;
L = 90; W = 60;
g = min(0.6, thickness * 0.35);
module ticks(spacing, along_x, origin, dir) {
  for (i = [1 : 10]) {
    len = (i % 10 == 0) ? 7 : (i % 5 == 0) ? 5 : 3;
    p = origin + dir * i * spacing;
    if (along_x) translate([p[0] - 0.3, origin[1] == 0 ? -0.01 : W - len + 0.01, thickness - g]) cube([0.6, len, g + 1]);
    else translate([origin[0] == 0 ? -0.01 : L - len + 0.01, p[1] - 0.3, thickness - g]) cube([len, 0.6, g + 1]);
  }
}
difference() {
  cube([L, W, thickness]);
  ticks(4, true, [0, 0], [1, 0]);   ticks(4, false, [0, 0], [0, 1]);      // 1:25 000 at the (0, 0) corner
  ticks(2, true, [L, W], [-1, 0]);  ticks(2, false, [L, W], [0, -1]);     // 1:50 000 at the (L, W) corner
  translate([12, 12, -1]) cylinder(h = thickness + 2, d = 2.4);                              // one dot
  for (d = [0, 4]) translate([L - 12 - d, W - 12, -1]) cylinder(h = thickness + 2, d = 2.4); // two dots
  translate([L / 2, W / 2, -1]) cylinder(h = thickness + 2, d = 5);                          // lanyard hole
}
