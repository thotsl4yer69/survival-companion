// Funnel printed mouth-down: rim, 45 degree cone, then the spout pointing up.
top_d = 110; spout_d = 18; spout_len = 35; wall = 1.8;
$fn = 96;
rim_h = 6;
cone_h = (top_d - spout_d) / 2;            // 45 degrees: printable without supports
difference() {
  union() {
    cylinder(h = rim_h, d = top_d);
    translate([0, 0, rim_h - 0.01]) cylinder(h = cone_h + 0.02, d1 = top_d, d2 = spout_d);
    translate([0, 0, rim_h + cone_h]) cylinder(h = spout_len, d1 = spout_d, d2 = spout_d * 0.85);
  }
  translate([0, 0, -0.01]) cylinder(h = rim_h + 0.02, d = top_d - 2 * wall);
  translate([0, 0, rim_h - 0.01]) cylinder(h = cone_h + 0.03, d1 = top_d - 2 * wall * 1.414, d2 = spout_d - 2 * wall * 1.414);
  translate([0, 0, rim_h + cone_h - 0.02]) cylinder(h = spout_len + 1, d1 = spout_d - 2 * wall, d2 = spout_d * 0.85 - 2 * wall);
  translate([top_d / 2 - wall * 2, 0, -0.01]) cube([wall * 4, 6, rim_h * 0.6], center = false);  // air vent notch
}
