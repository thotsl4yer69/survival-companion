// Pole sleeve: tube with a lead-in inside and a chamfer outside at both ends.
pole_d = 8.5; length = 100; wall = 2;
$fn = 72;
ri = (pole_d + 0.5) / 2;
ro = ri + wall;
c = min(1.2, wall * 0.6);
difference() {
  hull() { translate([0, 0, c]) cylinder(h = length - 2 * c, r = ro); cylinder(h = length, r = ro - c); }
  translate([0, 0, -1]) cylinder(h = length + 2, r = ri);
  translate([0, 0, -0.01]) cylinder(h = 1.01, r1 = ri + 0.6, r2 = ri);
  translate([0, 0, length - 1]) cylinder(h = 1.01, r1 = ri, r2 = ri + 0.6);
}
