// Dog-bone end insulator with chamfered holes.
cord_d = 4; length = 60; thickness = 8;
$fn = 48;
end_d = cord_d * 2 + 10;
hole = cord_d + 0.8;
c = min(1.5, thickness / 4);
span = max(length - end_d, end_d * 0.6);
difference() {
  linear_extrude(thickness) offset(r = -2) offset(delta = 2) union() {
    circle(d = end_d);
    translate([span, 0]) circle(d = end_d);
    translate([0, -end_d * 0.3]) square([span, end_d * 0.6]);
  }
  for (x = [0, span]) translate([x, 0, 0]) {
    translate([0, 0, -1]) cylinder(h = thickness + 2, d = hole);
    translate([0, 0, -0.01]) cylinder(h = c + 0.01, d1 = hole + 2 * c, d2 = hole);
    translate([0, 0, thickness - c]) cylinder(h = c + 0.01, d1 = hole, d2 = hole + 2 * c);
  }
}
