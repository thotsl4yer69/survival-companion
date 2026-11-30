// Slip float: tapered body with a sight tip and a line tube through the axis. Printed upright.
diameter = 22; length = 55; hole_d = 1.8;
$fn = 64;
body = length * 0.55;
difference() {
  union() {
    cylinder(h = 2, d1 = diameter - 4, d2 = diameter);                       // chamfered foot
    translate([0, 0, 1.99]) cylinder(h = body, d = diameter);
    translate([0, 0, body + 1.98]) cylinder(h = length - body - 2, d1 = diameter, d2 = max(6, diameter * 0.3));   // taper to the tip
  }
  translate([0, 0, -1]) cylinder(h = length + 2, d = hole_d + 0.4, $fn = 24);
}
