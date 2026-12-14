// Door bar bracket, lying on its side: U profile (back plate with screw flanges, two arms) extruded by the width.
bar_w = 45; depth = 60; width = 50; wall = 8; screw_d = 4.5;
$fn = 40;
fl = screw_d * 2 + 10;                         // screw flange each side of the U
gap = bar_w + 1.5;                             // timber slides in without binding
span = 2 * fl + 2 * wall + gap;
module profile() { offset(r = -3) offset(delta = 3) union() {
  square([wall, span]);                                                    // back plate (against the wall)
  translate([0, fl]) square([depth + wall, wall]);                          // arm
  translate([0, fl + wall + gap]) square([depth + wall, wall]);             // arm
  translate([depth + wall - 3, fl - 3]) square([3, wall + 6]);              // lip at the arm ends
  translate([depth + wall - 3, fl + wall + gap - 3]) square([3, wall + 6]);
} }
cs = min(screw_d / 2 + 0.3, wall - 3);
difference() {
  linear_extrude(width) profile();
  for (y = [fl / 2, span - fl / 2], z = [width * 0.28, width * 0.72]) translate([-1, y, z]) rotate([0, 90, 0]) {
    cylinder(h = wall + 2, d = screw_d + 0.5);
    translate([0, 0, wall + 1 - cs]) cylinder(h = cs + 0.01, d1 = screw_d + 0.5, d2 = screw_d + 0.5 + 2 * cs);
  }
}
