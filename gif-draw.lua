local I, DISPLAY_W = 5, 256
local G = (args and args._G) or _G
local M = G.math
local C = G.C_Timer

if G.andraCanvas then G.andraCanvas:Hide() end
G.andraCanvas = nil
local f = G.andraCanvas
if not f then
    f = G.CreateFrame("Frame", "andraCanvas", G.UIParent, "BackdropTemplate")
    f:SetBackdrop({
        bgFile   = "Interface/Buttons/WHITE8X8",
        edgeFile = "Interface/DialogFrame/UI-DialogBox-Border",
        edgeSize = 14,
        insets   = { left = I, right = I, top = I, bottom = I },
    })
    f:SetPoint("CENTER")
    f:SetFrameStrata("DIALOG")
    f:EnableMouse(true)
    f:SetMovable(true)
    f:SetClampedToScreen(true)
    f:RegisterForDrag("LeftButton")
    f:SetScript("OnDragStart", f.StartMoving)
    f:SetScript("OnDragStop", f.StopMovingOrSizing)
    f.pool = {}
    local closeBtn = G.CreateFrame("Button", nil, f, "UIPanelCloseButton")
    closeBtn:SetPoint("TOPRIGHT", 2, 2)
    closeBtn:SetScript("OnClick", function()
        if G.gifAnim then G.gifAnim.running = false end
        f:Hide()
    end)
    G.andraCanvas = f
end
f:Show()
f:SetBackdropColor(0, 0, 0, 0)

-- byte → base62 value lookup (avoids repeated string.find calls)
local BV = {}
do
    local CH = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
    for i = 1, #CH do BV[CH:byte(i)] = i - 1 end
end

local function draw(w)
    local P     = G.gifPalette
    local W     = G.gifCanvasW
    local H     = G.gifCanvasH
    local PALSZ = G.gifPalSz or 64
    local S  = DISPLAY_W / W
    f:SetSize(DISPLAY_W + I * 2, M.ceil(H * S) + I * 2)
    local idx = 1
    for i = 1, #w - 4, 5 do
        -- decode 5 base62 chars → packed integer
        local b1, b2, b3, b4, b5 = w:byte(i, i + 4)
        local n = ((((BV[b1] * 62 + BV[b2]) * 62 + BV[b3]) * 62 + BV[b4]) * 62 + BV[b5])
        -- unpack: n = ((x1*H + y)*W + (dx-1))*PALSZ + c
        local c    = n % PALSZ;           n = M.floor(n / PALSZ)
        local dx_1 = n % W;               n = M.floor(n / W)
        local y1   = n % H;               local x1 = M.floor(n / H)
        local x2   = x1 + dx_1 + 1
        local pi   = c * 3 + 1
        local tex  = f.pool[idx]
        if not tex then
            tex = f:CreateTexture(nil, "ARTWORK")
            f.pool[idx] = tex
        end
        tex:Show()
        tex:ClearAllPoints()
        tex:SetColorTexture(P[pi], P[pi + 1], P[pi + 2])
        local px = M.floor(x1 * S)
        local py = M.floor(y1 * S)
        tex:SetPoint("BOTTOMLEFT", f, "BOTTOMLEFT", I + px, I + py)
        tex:SetSize(M.max(1, M.ceil(x2 * S) - px), M.max(1, M.ceil((y1 + 1) * S) - py))
        idx = idx + 1
    end
    for i = idx, #f.pool do f.pool[i]:Hide() end
end

-- Validate loader data
local frames = G.gifFrames
local delays = G.gifDelays
if not frames or #frames == 0 then
    print("gifDraw: no data — run the _loader.lua script first.")
    return
end
if not G.gifPalette or not G.gifCanvasW or not G.gifCanvasH then
    print("gifDraw: missing palette/canvas — regenerate loader with current convert_gif.py.")
    return
end

-- Animation state
G.gifAnim = G.gifAnim or {}
local anim = G.gifAnim
anim.running = true
anim.frame   = 1
anim.gen = (anim.gen or 0) + 1
local myGen = anim.gen

local function drawFrame(idx)
    local raw = frames[idx]
    if raw and raw ~= "" then draw(raw) end
end

local function step()
    if not anim.running or anim.gen ~= myGen then return end
    anim.frame = (anim.frame % #frames) + 1
    drawFrame(anim.frame)
    C.After((delays[anim.frame] or 100) / 1000, step)
end

drawFrame(1)
C.After((delays[1] or 100) / 1000, step)
