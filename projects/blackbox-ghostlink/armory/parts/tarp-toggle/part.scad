// Tarp toggle: dog-bone with a filleted waist and a tie hole.
length = 50; width = 14; thickness = 8;
$fn = 48;
waist = width * 0.55;
linear_extrude(thickness) difference() {
  offset(r = -2) offset(delta = 2) union() {
    for (s = [-1, 1]) translate([s * (length / 2 - width / 2), 0]) circle(d = width);
    square([length - width, waist], center = true);
  }
  circle(d = min(3.5, waist * 0.5));
}
