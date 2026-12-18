bot "ScratchCode Example Bot"

sprite Mascot from "assets/bot_mascot.png" {
}

on message "!hello" {
  reply "Hello! Try the /ping command."
}

slash "ping" description "Send an embed with the bot mascot" {
  embed {
    title "Pong!"
    description "This reply was defined in a .sc file."
    color "#5865F2"
    field "Status" "Online"
    image "Mascot"
  }
  reply_sprite "Mascot"
}
