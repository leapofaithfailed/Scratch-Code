project "Scratch Counter"

var score = 0

sprite Counter {
  when flag {
    set score to 0
    go_to 0, 0
    say "Click me to score points!"
  }

  when clicked {
    change score by 1
    if score >= 5 {
      say "You reached 5 points!"
    }
  }
}
