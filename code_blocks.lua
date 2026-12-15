local LANGUAGE_MARKER = "^###lang:(%w+)"
local LISTING_TITLE = "^Listing%s*%d+%.%d+"
local MAXIMUM_TITLE_LENGTH = 120

local function merge_code_spans(inlines)
  local merged = pandoc.List()
  for _, inline in ipairs(inlines) do
    local previous = merged[#merged]
    local before_previous = merged[#merged - 1]
    if inline.t == "Code" and previous and previous.t == "Code" then
      merged[#merged] = pandoc.Code(previous.text .. inline.text)
    elseif inline.t == "Code" and previous and previous.t == "Space"
        and before_previous and before_previous.t == "Code" then
      merged[#merged - 1] = pandoc.Code(before_previous.text .. " " .. inline.text)
      merged:remove(#merged)
    else
      merged:insert(inline)
    end
  end
  return merged
end

local function drop_image_attributes(image)
  image.attr = pandoc.Attr()
  return image
end

local function starts_new_block(block)
  return block.text:match(LANGUAGE_MARKER) ~= nil
end

local function merge_continuations(blocks)
  local merged = pandoc.List()
  for _, block in ipairs(blocks) do
    local previous = merged[#merged]
    local continues = block.t == "CodeBlock" and previous and previous.t == "CodeBlock"
      and not starts_new_block(block)
    if continues then
      merged[#merged] = pandoc.CodeBlock(previous.text .. "\n" .. block.text, previous.attr)
    else
      merged:insert(block)
    end
  end
  return merged
end

local function finalize_code_block(block)
  local language = block.text:match(LANGUAGE_MARKER) or "java"
  local code = block.text:gsub("^###lang:%w+\n?", "")
  return pandoc.CodeBlock(code, pandoc.Attr("", { language }))
end

local function is_listing_title(text)
  return text:match(LISTING_TITLE) ~= nil
    and #text <= MAXIMUM_TITLE_LENGTH
    and not text:match("[%.:]$")
end

local function emphasize_listing_title(paragraph)
  local text = pandoc.utils.stringify(paragraph)
  local already_strong = paragraph.content[1] and paragraph.content[1].t == "Strong"
  if is_listing_title(text) and not already_strong then
    return pandoc.Para({ pandoc.Strong(paragraph.content) })
  end
end

return {
  { Inlines = merge_code_spans, Image = drop_image_attributes },
  { Blocks = merge_continuations },
  { CodeBlock = finalize_code_block, Para = emphasize_listing_title },
}
