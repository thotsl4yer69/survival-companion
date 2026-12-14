// Line tensioner v2: rounded slab, three holes chamfered on both faces.
cord_d = 3; thickness = 5;
$fn = 48;
hole = cord_d + 0.6;
pitch = hole + 5;
len = pitch * 2 + hole + 8;
w = hole + 8;
c = min(1, thickness / 4);
difference() {
  hull() {
    translate([w / 2, w / 2, 0]) cylinder(h = thickness, d = w);
    translate([len - w / 2, w / 2, 0]) cylinder(h = thickness, d = w);
  }
  for (i = [0 : 2]) translate([w / 2 + i * ((len - w) / 2), w / 2, 0]) {
    translate([0, 0, -1]) cylinder(h = thickness + 2, d = hole);
    translate([0, 0, -0.01]) cylinder(h = c + 0.01, d1 = hole + 2 * c, d2 = hole);
    translate([0, 0, thickness - c]) cylinder(h = c + 0.01, d1 = hole, d2 = hole + 2 * c);
  }
}
