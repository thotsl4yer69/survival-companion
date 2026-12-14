// Dipole centre insulator: bar with wire anchors, a hanging tab and a coax tab with tie slots.
wire_d = 2; coax_d = 5; length = 80; thickness = 6;
$fn = 40;
bar_w = 16;
tab = max(coax_d + 12, 18);
hole = max(2, wire_d + 0.8);
c = 0.8;
ty = -bar_w / 2 - tab / 2 + 3;                       // coax tab centre
module outline() { offset(r = 3) offset(delta = -3) union() {
  square([length, bar_w], center = true);
  translate([0, bar_w / 2 + 3]) square([16, 12], center = true);
  translate([0, ty]) square([coax_d + 20, tab], center = true);
} }
difference() {
  linear_extrude(thickness) difference() {
    outline();
    translate([0, bar_w / 2 + 4]) circle(d = 5);                                           // hanging hole
    translate([0, ty]) circle(d = coax_d + 0.5);                                           // coax
    for (s = [-1, 1]) translate([s * (coax_d / 2 + 5), ty]) square([2.4, 5], center = true);  // tie slots
  }
  for (s = [-1, 1], x = [length / 2 - 5, length / 2 - 13]) translate([s * x, 0, 0]) {
    translate([0, 0, -1]) cylinder(h = thickness + 2, d = hole);
    translate([0, 0, -0.01]) cylinder(h = c + 0.01, d1 = hole + 2 * c, d2 = hole);
    translate([0, 0, thickness - c]) cylinder(h = c + 0.01, d1 = hole, d2 = hole + 2 * c);
  }
}
