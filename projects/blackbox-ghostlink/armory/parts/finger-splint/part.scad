// Finger splint v2.1: chamfered tube (cylinders only, robust in every OpenSCAD), open back, rounded vents.
finger_d = 19; length = 45; wall = 2;
$fn = 72;
inner = finger_d + 2;             // room for padding
ri = inner / 2; ro = ri + wall;
// Inner and outer chamfers meet at each end; together they must leave a solid ring on the bed. v2 used
// wall * 0.6 each (1.2 x wall in total), so the first layer was empty and the part floated (OrcaSlicer refused
// it for the AD5M). wall * 0.25 each leaves half the wall (0.8 to 1.5 mm, two or more perimeters) on the bed.
c = min(0.8, wall * 0.25);
module chamfered_tube(ri, ro, h, c) {
  difference() {
    hull() { translate([0, 0, c]) cylinder(h = h - 2 * c, r = ro); cylinder(h = h, r = ro - c); }
    translate([0, 0, -1]) cylinder(h = h + 2, r = ri);
    translate([0, 0, -0.01]) cylinder(h = c + 0.01, r1 = ri + c, r2 = ri);
    translate([0, 0, h - c]) cylinder(h = c + 0.01, r1 = ri, r2 = ri + c);
  }
}
difference() {
  chamfered_tube(ri, ro, length, c);
  translate([-ro - 1, ri * 0.36, -1]) cube([2 * ro + 2, ro, length + 2]);                         // open back
  for (z = [8 : 9 : length - 9]) translate([0, -ro - 1, z + 2]) rotate([-90, 0, 0])
    hull() for (x = [-ri * 0.55, ri * 0.55]) translate([x, 0, 0]) cylinder(h = ro * 0.9, d = 3.5);    // vents
}
