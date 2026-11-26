// Knurled knob with a D or round bore and an indicator groove.
shaft_d = 6; flat = 1.5; knob_d = 28; height = 16;
$fn = 72;
ridges = max(12, round(knob_d * 1.1));
bore_d = shaft_d + 0.15;
difference() {
  union() {
    cylinder(h = height, d = knob_d - 2);
    for (i = [0 : ridges - 1]) rotate([0, 0, i * 360 / ridges]) translate([knob_d / 2 - 1.6, 0, 0]) cylinder(h = height, d = 2.4, $fn = 12);
  }
  translate([0, 0, 2]) difference() {
    cylinder(h = height, d = bore_d);
    if (flat > 0) translate([bore_d / 2 - flat, -bore_d, -1]) cube([bore_d, bore_d * 2, height + 2]);
  }
  translate([-0.75, knob_d / 2 - 6, -1]) cube([1.5, 6, 1.6]);   // pointer groove on the face
}
