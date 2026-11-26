// Three-hole line tensioner.
cord_d = 3; thickness = 4;
$fn = 48;
hole = cord_d + 0.6;
pitch = hole + 5;
len = pitch * 2 + hole + 8;
w = hole + 8;
difference() {
  hull() {
    translate([w / 2, w / 2, 0]) cylinder(h = thickness, d = w);
    translate([len - w / 2, w / 2, 0]) cylinder(h = thickness, d = w);
  }
  for (i = [0 : 2]) translate([w / 2 + i * ((len - w) / 2), w / 2, -1]) cylinder(h = thickness + 2, d = hole);
}
