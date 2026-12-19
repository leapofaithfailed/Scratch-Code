import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock
from contextlib import redirect_stdout
from io import StringIO

from scratchcode import cli
from scratchcode.compiler import CompileError, compile_file
from scratchcode.scj import compile_minecraft_scj, compile_scj


class ScjTests(unittest.TestCase):
    def test_scj_generates_java_with_entry_point_and_control_flow(self):
        source = (
            "class Demo {\n"
            "  main() {\n"
            '    let message = "true"\n'
            "    var score = 0\n"
            "    repeat (3) {\n"
            "      score++\n"
            "    }\n"
            "    if (score == 3 && !false) {\n"
            "      println(message)\n"
            "    } else {\n"
            '      print("no")\n'
            "    }\n"
            "  }\n"
            "}\n"
        )

        class_name, java_source = compile_scj(source)

        self.assertEqual(class_name, "Demo")
        self.assertIn("public static void main(String[] args)", java_source)
        self.assertIn('var message = "true";', java_source)
        self.assertIn("for (int __scj_loop_1 = 0;", java_source)
        self.assertIn("if (((score == 3) && (!false)))", java_source)
        self.assertIn("System.out.println(message);", java_source)
        self.assertIn("System.out.print(\"no\");", java_source)

    def test_scj_functions_require_a_return_value_on_every_path(self):
        source = (
            "class Demo {\n"
            "  function greet(boolean friendly) {\n"
            '    if (friendly) {\n      return "hello"\n    }\n'
            "  }\n"
            "  main() {\n  }\n"
            "}\n"
        )

        with self.assertRaisesRegex(CompileError, "must return a value on every path"):
            compile_scj(source)

    @unittest.skipUnless(
        shutil.which("javac") and shutil.which("jar") and shutil.which("java"),
        "A Java JDK is required for SCJ language feature test",
    )
    def test_scj_functions_lists_interpolation_and_math_run(self):
        source = (
            "class Features {\n"
            "  function String greet(String name) {\n"
            '    return "Hello {name}!"\n'
            "  }\n"
            "  function int add(int left, int right) {\n"
            "    return left + right\n"
            "  }\n"
            "  main() {\n"
            '    list messages = ["Ready"]\n'
            '    add greet("Ada") to messages\n'
            "    println(messages[1])\n"
            "    println(size(messages))\n"
            '    println(contains(messages, "Ready"))\n'
            "    println(add(2, 3))\n"
            '    println("literal {{braces}}")\n'
            "    clear messages\n"
            "    println(size(messages))\n"
            "  }\n"
            "}\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "Features.scj"
            source_path.write_text(source, encoding="utf-8")
            jar_path = compile_file(source_path, root / "Features.jar", target="jar")
            result = subprocess.run(
                ["java", "-jar", str(jar_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            ["Hello Ada!", "2", "true", "5", "literal {braces}", "0"],
        )

    def test_minecraft_plugin_generates_commands_events_and_config(self):
        source_path = Path(__file__).resolve().parents[1] / "examples/minecraft/WelcomePlugin.scj"
        class_name, java_source, plugin_yml, config_yml = compile_minecraft_scj(
            source_path.read_text(encoding="utf-8")
        )

        self.assertEqual(class_name, "WelcomePlugin")
        self.assertIn("extends JavaPlugin implements Listener", java_source)
        self.assertIn('getCommand("hello")', java_source)
        self.assertIn("registerEvents(this, this)", java_source)
        self.assertIn('{config:welcome}', java_source)
        self.assertIn("private String greeting(String name)", java_source)
        self.assertIn("for (int index = 0; index < args.length; index++)", java_source)
        self.assertIn("runTaskLater(this", java_source)
        self.assertIn("runTaskTimer(this", java_source)
        self.assertIn("reloadScratchConfig();", java_source)
        self.assertIn("world.setTime((long) (", java_source)
        self.assertIn("PotionEffectType.getByName", java_source)
        self.assertIn('args[0].equalsIgnoreCase("reload")', java_source)
        self.assertIn('sender.hasPermission("welcome.staff")', java_source)
        self.assertIn("Only players can use this command.", java_source)
        self.assertIn('permission: "welcome.hello"', plugin_yml)
        self.assertIn('permission-message: "You cannot use this command."', plugin_yml)
        self.assertIn('welcome: "Welcome to the server!"', config_yml)
        self.assertIn("max-gifts: 3", config_yml)
        self.assertIn("gift-effects: true", config_yml)
        self.assertIn("permissions:", plugin_yml)
        self.assertIn("welcome.staff:", plugin_yml)

    def test_minecraft_plugin_rejects_unsupported_events(self):
        source = 'plugin Demo {\n  on block_damage {\n  }\n}\n'

        with self.assertRaisesRegex(CompileError, "unknown Minecraft plugin statement"):
            compile_minecraft_scj(source)

    def test_minecraft_command_can_be_subcommand_only(self):
        source = (
            'plugin Demo {\n'
            '  command "tools" {\n'
            '    subcommand "reload" message "Reloaded."\n'
            '  }\n'
            '}\n'
        )

        _class_name, java_source, _plugin_yml, _config_yml = compile_minecraft_scj(source)

        self.assertIn('args[0].equalsIgnoreCase("reload")', java_source)

    def test_minecraft_chat_event_runs_actions_on_server_thread(self):
        source = (
            "plugin ChatPlugin {\n"
            "  on chat {\n"
            '    message "Thanks for chatting, {player}."\n'
            "  }\n"
            "}\n"
        )

        _class_name, java_source, _plugin_yml, _config_yml = compile_minecraft_scj(source)

        self.assertIn("Bukkit.getScheduler().runTask(this, () -> {", java_source)
        self.assertIn("player.sendMessage(render(", java_source)

    @unittest.skipUnless(
        shutil.which("javac") and shutil.which("jar"),
        "A Java JDK is required for Minecraft plugin build test",
    )
    def test_minecraft_plugin_builds_against_supplied_api_and_packages_metadata(self):
        api_sources = {
            "org/bukkit/Bukkit.java": """
                package org.bukkit;
                import org.bukkit.scheduler.BukkitScheduler;
                public final class Bukkit {
                    public static void broadcastMessage(String message) {}
                    public static BukkitScheduler getScheduler() { return new BukkitScheduler(); }
                }
            """,
            "org/bukkit/World.java": """
                package org.bukkit;
                public class World {
                    public void setTime(long time) {}
                    public void setStorm(boolean storm) {}
                    public void setThundering(boolean thundering) {}
                }
            """,
            "org/bukkit/Location.java": """
                package org.bukkit;
                public class Location {
                    public Location(World world, double x, double y, double z) {}
                }
            """,
            "org/bukkit/GameMode.java": """
                package org.bukkit;
                public enum GameMode { SURVIVAL, CREATIVE, ADVENTURE, SPECTATOR }
            """,
            "org/bukkit/Material.java": """
                package org.bukkit;
                public enum Material { DIAMOND }
            """,
            "org/bukkit/Server.java": """
                package org.bukkit;
                import org.bukkit.plugin.PluginManager;
                public class Server {
                    public PluginManager getPluginManager() { return new PluginManager(); }
                }
            """,
            "org/bukkit/command/CommandSender.java": """
                package org.bukkit.command;
                public interface CommandSender {
                    void sendMessage(String message);
                    boolean hasPermission(String permission);
                }
            """,
            "org/bukkit/command/Command.java": """
                package org.bukkit.command;
                public class Command {}
            """,
            "org/bukkit/command/CommandExecutor.java": """
                package org.bukkit.command;
                public interface CommandExecutor {
                    boolean onCommand(CommandSender sender, Command command, String label, String[] args);
                }
            """,
            "org/bukkit/command/PluginCommand.java": """
                package org.bukkit.command;
                public class PluginCommand {
                    public void setExecutor(CommandExecutor executor) {}
                }
            """,
            "org/bukkit/entity/Player.java": """
                package org.bukkit.entity;
                import org.bukkit.GameMode;
                import org.bukkit.Location;
                import org.bukkit.World;
                import org.bukkit.command.CommandSender;
                import org.bukkit.inventory.PlayerInventory;
                import org.bukkit.potion.PotionEffect;
                public interface Player extends CommandSender {
                    String getName();
                    World getWorld();
                    double getMaxHealth();
                    double getHealth();
                    void setHealth(double health);
                    int getFoodLevel();
                    void setFoodLevel(int level);
                    boolean teleport(Location location);
                    PlayerInventory getInventory();
                    void addPotionEffect(PotionEffect effect);
                    void kickPlayer(String message);
                    void setGameMode(GameMode mode);
                }
            """,
            "org/bukkit/event/Listener.java": """
                package org.bukkit.event;
                public interface Listener {}
            """,
            "org/bukkit/event/EventHandler.java": """
                package org.bukkit.event;
                import java.lang.annotation.ElementType;
                import java.lang.annotation.Target;
                @Target(ElementType.METHOD)
                public @interface EventHandler {}
            """,
            "org/bukkit/event/player/PlayerJoinEvent.java": """
                package org.bukkit.event.player;
                import org.bukkit.entity.Player;
                public class PlayerJoinEvent { public Player getPlayer() { return null; } }
            """,
            "org/bukkit/event/player/PlayerQuitEvent.java": """
                package org.bukkit.event.player;
                import org.bukkit.entity.Player;
                public class PlayerQuitEvent { public Player getPlayer() { return null; } }
            """,
            "org/bukkit/event/player/AsyncPlayerChatEvent.java": """
                package org.bukkit.event.player;
                import org.bukkit.entity.Player;
                public class AsyncPlayerChatEvent { public Player getPlayer() { return null; } }
            """,
            "org/bukkit/event/block/BlockBreakEvent.java": """
                package org.bukkit.event.block;
                import org.bukkit.entity.Player;
                public class BlockBreakEvent { public Player getPlayer() { return null; } }
            """,
            "org/bukkit/event/block/BlockPlaceEvent.java": """
                package org.bukkit.event.block;
                import org.bukkit.entity.Player;
                public class BlockPlaceEvent { public Player getPlayer() { return null; } }
            """,
            "org/bukkit/event/entity/PlayerDeathEvent.java": """
                package org.bukkit.event.entity;
                import org.bukkit.entity.Player;
                public class PlayerDeathEvent { public Player getEntity() { return null; } }
            """,
            "org/bukkit/event/player/PlayerRespawnEvent.java": """
                package org.bukkit.event.player;
                import org.bukkit.entity.Player;
                public class PlayerRespawnEvent { public Player getPlayer() { return null; } }
            """,
            "org/bukkit/event/player/PlayerInteractEvent.java": """
                package org.bukkit.event.player;
                import org.bukkit.entity.Player;
                public class PlayerInteractEvent { public Player getPlayer() { return null; } }
            """,
            "org/bukkit/plugin/PluginManager.java": """
                package org.bukkit.plugin;
                import org.bukkit.event.Listener;
                import org.bukkit.plugin.java.JavaPlugin;
                public class PluginManager {
                    public void registerEvents(Listener listener, JavaPlugin plugin) {}
                }
            """,
            "org/bukkit/plugin/java/JavaPlugin.java": """
                package org.bukkit.plugin.java;
                import org.bukkit.Server;
                import org.bukkit.command.PluginCommand;
                import org.bukkit.configuration.file.FileConfiguration;
                public class JavaPlugin {
                    public void onEnable() {}
                    public void reloadConfig() {}
                    public FileConfiguration getConfig() { return new FileConfiguration(); }
                    public void saveConfig() {}
                    public Server getServer() { return new Server(); }
                    public PluginCommand getCommand(String name) { return new PluginCommand(); }
                }
            """,
            "org/bukkit/scheduler/BukkitScheduler.java": """
                package org.bukkit.scheduler;
                import org.bukkit.plugin.java.JavaPlugin;
                public class BukkitScheduler {
                    public void runTask(JavaPlugin plugin, Runnable task) {}
                    public void runTaskLater(JavaPlugin plugin, Runnable task, long delay) {}
                    public void runTaskTimer(JavaPlugin plugin, Runnable task, long delay, long period) {}
                }
            """,
            "org/bukkit/inventory/ItemStack.java": """
                package org.bukkit.inventory;
                import org.bukkit.Material;
                public class ItemStack {
                    public ItemStack(Material material, int amount) {}
                }
            """,
            "org/bukkit/inventory/PlayerInventory.java": """
                package org.bukkit.inventory;
                public class PlayerInventory {
                    public void addItem(ItemStack... items) {}
                }
            """,
            "org/bukkit/potion/PotionEffectType.java": """
                package org.bukkit.potion;
                public class PotionEffectType {
                    public static PotionEffectType getByName(String name) { return new PotionEffectType(); }
                }
            """,
            "org/bukkit/potion/PotionEffect.java": """
                package org.bukkit.potion;
                public class PotionEffect {
                    public PotionEffect(PotionEffectType type, int duration, int amplifier) {}
                }
            """,
            "org/bukkit/configuration/file/FileConfiguration.java": """
                package org.bukkit.configuration.file;
                public class FileConfiguration {
                    public void addDefault(String key, Object value) {}
                    public Object get(String key, Object fallback) { return fallback; }
                    public FileConfigurationOptions options() { return new FileConfigurationOptions(); }
                    public String getString(String key, String fallback) { return fallback; }
                }
            """,
            "org/bukkit/configuration/file/FileConfigurationOptions.java": """
                package org.bukkit.configuration.file;
                public class FileConfigurationOptions {
                    public FileConfigurationOptions copyDefaults(boolean value) { return this; }
                }
            """,
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_directory = root / "api-src"
            class_directory = root / "api-classes"
            source_paths = []
            for name, content in api_sources.items():
                source_path = source_directory / name
                source_path.parent.mkdir(parents=True, exist_ok=True)
                source_path.write_text(content, encoding="utf-8")
                source_paths.append(str(source_path))
            class_directory.mkdir()
            subprocess.run(
                ["javac", "-d", str(class_directory), *source_paths],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            api_jar = root / "bukkit-api.jar"
            subprocess.run(
                ["jar", "--create", "--file", str(api_jar), "-C", str(class_directory), "."],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
            source_path = Path(__file__).resolve().parents[1] / "examples/minecraft/WelcomePlugin.scj"
            jar_path = root / "WelcomePlugin.jar"
            compile_file(
                source_path,
                jar_path,
                target="minecraft",
                minecraft_api=[api_jar],
            )
            chat_source = root / "ChatPlugin.scj"
            chat_source.write_text(
                "plugin ChatPlugin {\n"
                "  on chat {\n"
                '    message "Thanks for chatting, {player}."\n'
                "  }\n"
                "}\n",
                encoding="utf-8",
            )
            chat_jar = root / "ChatPlugin.jar"
            compile_file(
                chat_source,
                chat_jar,
                target="minecraft",
                minecraft_api=[api_jar],
            )

            with zipfile.ZipFile(jar_path) as plugin_jar:
                entries = plugin_jar.namelist()
                plugin_yml = plugin_jar.read("plugin.yml").decode("utf-8")
                config_yml = plugin_jar.read("config.yml").decode("utf-8")
            with zipfile.ZipFile(chat_jar) as plugin_jar:
                chat_entries = plugin_jar.namelist()

        self.assertIn("WelcomePlugin.class", entries)
        self.assertNotIn("org/bukkit/Bukkit.class", entries)
        self.assertIn("commands:", plugin_yml)
        self.assertIn("api-version: \"1.13\"", plugin_yml)
        self.assertIn('welcome: "Welcome to the server!"', config_yml)
        self.assertIn("ChatPlugin.class", chat_entries)

    def test_minecraft_target_requires_api_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "Plugin.scj"
            source_path.write_text("plugin Plugin {\n}\n", encoding="utf-8")

            with self.assertRaisesRegex(CompileError, "pass --minecraft-api PATH"):
                compile_file(
                    source_path,
                    root / "Plugin.jar",
                    target="minecraft",
                )

    @unittest.skipUnless(
        shutil.which("javac") and shutil.which("jar") and shutil.which("java"),
        "A Java JDK is required for executable JAR test",
    )
    def test_scj_compiles_and_runs_as_a_jar(self):
        source = (
            "class MiniApp {\n"
            "  main() {\n"
            '    let label = "true"\n'
            "    var score = 0\n"
            "    repeat (3) {\n"
            "      score = score + 1\n"
            "    }\n"
            "    if (score == 3 && !false) {\n"
            '      println(label + " " + score)\n'
            "    } else {\n"
            '      println("wrong")\n'
            "    }\n"
            "  }\n"
            "}\n"
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "app.scj"
            source_path.write_text(source, encoding="utf-8")
            java_path = compile_file(source_path, root / "MiniApp.java", target="java")
            jar_path = compile_file(source_path, root / "app.jar", target="jar")
            java_source = java_path.read_text(encoding="utf-8")
            result = subprocess.run(
                ["java", "-jar", str(jar_path)],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertIn("public class MiniApp", java_source)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "true 3")

    @unittest.skipUnless(
        shutil.which("javac") and shutil.which("jar") and shutil.which("java"),
        "A Java JDK is required for executable JAR test",
    )
    def test_scj_project_compiles_all_sources_into_one_jar(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "projects" / "MultiFile"
            project.mkdir(parents=True)
            (project / "Main.scj").write_text(
                'class Main {\n  main() {\n    println(Other.greet("project"))\n  }\n}\n',
                encoding="utf-8",
            )
            (project / "Other.scj").write_text(
                "class Other {\n"
                "  function greet(name) {\n"
                '    return "Hello {name}"\n'
                "  }\n"
                '  main() {\n    println("other class")\n  }\n'
                "}\n",
                encoding="utf-8",
            )
            jar_path = project.parent / "MultiFile.jar"

            compiled = compile_file(project, jar_path, target="jar")
            main_result = subprocess.run(
                ["java", "-jar", str(compiled)],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )
            other_result = subprocess.run(
                ["java", "-cp", str(compiled), "Other"],
                check=False,
                capture_output=True,
                text=True,
                timeout=10,
            )

        self.assertEqual(main_result.returncode, 0, main_result.stderr)
        self.assertEqual(main_result.stdout.strip(), "Hello project")
        self.assertEqual(other_result.returncode, 0, other_result.stderr)
        self.assertEqual(other_result.stdout.strip(), "other class")

    def test_scj_project_requires_main_class_for_multiple_files(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            for name in ("One", "Two"):
                (project / f"{name}.scj").write_text(
                    f"class {name} {{\n  main() {{\n  }}\n}}\n",
                    encoding="utf-8",
                )

            with self.assertRaisesRegex(CompileError, "need a Main.scj"):
                compile_file(project, project.parent / "project.jar", target="jar")

    def test_scj_rejects_unknown_syntax_and_wrong_output_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source_path = root / "demo.scj"
            source_path.write_text(
                "class Demo {\n  main() {\n    teleport()\n  }\n}\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(CompileError, "unknown .scj statement"):
                compile_file(source_path, root / "Demo.java", target="java")

            source_path.write_text("class Demo {\n  main() {\n  }\n}\n", encoding="utf-8")
            with self.assertRaisesRegex(CompileError, "filename must match"):
                compile_file(source_path, root / "Wrong.java", target="java")

    def test_cli_defaults_scj_sources_to_java_output(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "Demo.scj"
            source.write_text("class Demo {\n  main() {\n  }\n}\n", encoding="utf-8")
            with (
                mock.patch.object(cli, "compile_file", return_value=Path("Demo.java")) as compile_mock,
                redirect_stdout(StringIO()),
            ):
                result = cli.main([str(source)])

        self.assertEqual(result, 0)
        compile_mock.assert_called_once_with(source, None, target="java")

    def test_cli_defaults_scj_project_folders_to_jar(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            with (
                mock.patch.object(cli, "compile_file", return_value=Path("Project.jar")) as compile_mock,
                redirect_stdout(StringIO()),
            ):
                result = cli.main([str(project)])

        self.assertEqual(result, 0)
        compile_mock.assert_called_once_with(project, None, target="jar")

    def test_cli_passes_minecraft_api_paths_to_compiler(self):
        api_path = Path("paper-api.jar")
        with (
            mock.patch.object(cli, "compile_file", return_value=Path("Plugin.jar")) as compile_mock,
            redirect_stdout(StringIO()),
        ):
            result = cli.main([
                "Plugin.scj",
                "--target",
                "minecraft",
                "--minecraft-api",
                str(api_path),
            ])

        self.assertEqual(result, 0)
        compile_mock.assert_called_once_with(
            Path("Plugin.scj"),
            None,
            target="minecraft",
            minecraft_api=[api_path],
        )

    def test_cli_detects_minecraft_plugin_syntax_in_scj_file(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "Plugin.scj"
            source.write_text("plugin Plugin {\n}\n", encoding="utf-8")
            with (
                mock.patch.object(cli, "compile_file", return_value=Path("Plugin.jar")) as compile_mock,
                redirect_stdout(StringIO()),
            ):
                result = cli.main([str(source)])

        self.assertEqual(result, 0)
        compile_mock.assert_called_once_with(source, None, target="minecraft")


if __name__ == "__main__":
    unittest.main()
