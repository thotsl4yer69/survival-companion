// Hex key T-handle: stadium grip, hex socket through the middle, groove for the long leg.
key_af = 5; handle_len = 90; thickness = 14;
$fn = 48;
hole = key_af + 0.25;
t = max(thickness, hole + 4);
hw = max(22, key_af * 3 + 10);
difference() {
  linear_extrude(t) hull() {
    translate([-handle_len / 2 + hw / 2, 0]) circle(d = hw);
    translate([handle_len / 2 - hw / 2, 0]) circle(d = hw);
  }
  translate([0, 0, -1]) rotate([0, 0, 30]) cylinder(h = t + 2, d = hole / cos(30), $fn = 6);
  translate([0, -hole / 2, t - hole * 0.9]) cube([handle_len, hole, hole]);
  for (x = [-handle_len / 2 + hw * 0.55, handle_len / 2 - hw * 0.55], s = [-1, 1])
    translate([x, s * (hw / 2 + 2.2), -1]) cylinder(h = t + 2, d = 6);                         // finger grips
}
