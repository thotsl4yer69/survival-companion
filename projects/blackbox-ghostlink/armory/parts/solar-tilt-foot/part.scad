// Wedge with a lip slot for the panel frame and a ground peg hole.
angle = 37; frame_t = 35; width = 30;
$fn = 48;
base = 90;
h = base * tan(angle);
lip = 6;
difference() {
  linear_extrude(height = width) polygon([[0, 0], [base, 0], [0, h]]);
  rotate([0, 0, 90 - angle]) translate([h * 0.35, -lip - 3, -1]) cube([frame_t + 1, lip, width + 2]);
  translate([base * 0.75, -1, width / 2]) rotate([-90, 0, 0]) cylinder(h = 12, d = 6.5);   // peg hole
}
