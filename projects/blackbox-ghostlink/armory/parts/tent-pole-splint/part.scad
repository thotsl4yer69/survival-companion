// Pole sleeve: tube with a lead-in inside and a chamfer outside at both ends.
pole_d = 8.5; length = 100; wall = 2;
$fn = 72;
ri = (pole_d + 0.5) / 2;
ro = ri + wall;
// The outer chamfer and the inner lead-in meet at each end and must leave a solid ring on the bed. v1.0 used
// wall * 0.6 outside plus 0.6 mm inside, leaving 0.2 mm at wall 2 (an empty first layer; OrcaSlicer refused it
// for the AD5M). Each is now at most a quarter of the wall, so half the wall (0.8 to 1.75 mm) meets the bed.
c = min(0.8, wall * 0.25);
lead = min(0.6, wall * 0.25);
difference() {
  hull() { translate([0, 0, c]) cylinder(h = length - 2 * c, r = ro); cylinder(h = length, r = ro - c); }
  translate([0, 0, -1]) cylinder(h = length + 2, r = ri);
  translate([0, 0, -0.01]) cylinder(h = 1.01, r1 = ri + lead, r2 = ri);
  translate([0, 0, length - 1]) cylinder(h = 1.01, r1 = ri, r2 = ri + lead);
}
