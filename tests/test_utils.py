"""Unit tests for utility helpers."""

from pathlib import Path
import pytest

from pdftool.utils import (
    format_size,
    parse_size,
    reset_allocated_paths,
    sanitize_filename,
    unique_path,
)


def test_parse_size_valid():
    assert parse_size("500B") == 500
    assert parse_size("500 B") == 500
    assert parse_size("500KB") == 500 * 1024
    assert parse_size("500kb") == 500 * 1024
    assert parse_size("10MB") == 10 * 1024 * 1024
    assert parse_size("1.5GB") == int(round(1.5 * 1024**3))
    assert parse_size("1TB") == 1024**4
    assert parse_size("1024") == 1024


def test_parse_size_invalid():
    with pytest.raises(ValueError, match="Invalid size string"):
        parse_size("invalid")
    with pytest.raises(ValueError, match="Size string cannot be empty"):
        parse_size("   ")
    with pytest.raises(ValueError, match="Unknown size unit"):
        parse_size("500XYZ")


def test_format_size():
    assert format_size(500) == "500 B"
    assert format_size(1024) == "1.00 KB"
    assert format_size(1048576) == "1.00 MB"
    assert format_size(1073741824) == "1.00 GB"


def test_sanitize_filename():
    # Invalid characters replaced
    assert sanitize_filename("hello:world/foo?bar") == "hello_world_foo_bar"
    assert sanitize_filename('test<file>"name"|*') == "test_file__name___"
    
    # Trailing dots and spaces stripped
    assert sanitize_filename("my_file...   ") == "my_file"
    
    # Whitespace collapsed
    assert sanitize_filename("hello    world   test") == "hello world test"
    
    # Fallback to untitled if empty
    assert sanitize_filename("     ") == "untitled"
    assert sanitize_filename("...") == "untitled"
    
    # Windows reserved names prefixed with _
    assert sanitize_filename("con") == "_con"
    assert sanitize_filename("CON") == "_CON"
    assert sanitize_filename("prn.pdf") == "_prn.pdf"
    assert sanitize_filename("aux") == "_aux"
    assert sanitize_filename("nul") == "_nul"
    assert sanitize_filename("com1") == "_com1"
    assert sanitize_filename("lpt9") == "_lpt9"
    
    # Max length truncation
    long_name = "a" * 100
    assert len(sanitize_filename(long_name, max_len=50)) == 50


def test_unique_path():
    reset_allocated_paths()
    p = Path("out/part.pdf")
    
    # First call returns original path
    u1 = unique_path(p)
    assert u1 == Path("out/part.pdf")
    
    # Second call appends _2
    u2 = unique_path(p)
    assert u2 == Path("out/part_2.pdf")
    
    # Third call appends _3
    u3 = unique_path(p)
    assert u3 == Path("out/part_3.pdf")
    
    # Different stem gets its own sequence
    p_other = Path("out/other.pdf")
    o1 = unique_path(p_other)
    assert o1 == Path("out/other.pdf")
    o2 = unique_path(p_other)
    assert o2 == Path("out/other_2.pdf")
