// Hand-line reel: two 45-degree flanges make a V groove (prints without supports), flat lips top and bottom.
diameter = 110; groove = 12; hand_hole = 62;
$fn = 120;
R = diameter / 2;
g = min(groove, (R - hand_hole / 2) - 6);       // keep at least 6 mm of solid ring inside the groove
lip = 2.4;
hh = min(hand_hole, diameter - 2 * g - 12);
H = 2 * lip + 2 * g;
difference() {
  union() {
    cylinder(h = lip, r = R);
    translate([0, 0, lip - 0.01]) cylinder(h = g + 0.01, r1 = R, r2 = R - g);
    translate([0, 0, lip + g - 0.01]) cylinder(h = g + 0.01, r1 = R - g, r2 = R);
    translate([0, 0, H - lip - 0.01]) cylinder(h = lip + 0.01, r = R);
  }
  translate([0, 0, -1]) cylinder(h = H + 2, d = hh);                                      // hand hole
  translate([0, 0, -0.01]) cylinder(h = 1.2, d1 = hh + 2.4, d2 = hh);                    // soft edges on the grip
  translate([0, 0, H - 1.19]) cylinder(h = 1.2, d1 = hh, d2 = hh + 2.4);
  for (a = [0, 180]) rotate([0, 0, a]) translate([R - 6, -0.5, H - lip - 0.5]) cube([7, 1, lip + 1]);   // line slits
  rotate([0, 0, 90]) translate([R - 4, 0, H - lip - 1]) cylinder(h = lip + 2, d = 2.5);                  // hook keeper
}
