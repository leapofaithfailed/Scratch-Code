project "JavaScript Click Demo"

var clicks = 0

sprite Clicker {
  when flag {
    set clicks to 0
    say "Click the sprite three times!"
  }

  when clicked {
    change clicks by 1
    if clicks >= 3 {
      say "Three clicks! Nice work."
    } else {
      say "Keep clicking!"
    }
  }
}
