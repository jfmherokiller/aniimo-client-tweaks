"""Source-level patch for restricted-area visual-only twining."""

PETS_ENTRY = "xfs/luascripts/Entities/SpaceEntities/PlayerComponent/ClientPetsComponent.lua"
HUD_ENTRY = "xfs/luascripts/Guis/Panels/HudV2/BaseComponent/HpUIComponent.lua"
FUSE_ENTRY = "xfs/luascripts/Guis/Panels/HudV2/BaseComponent/HpFuseUIComponent.lua"
ENTRIES = (PETS_ENTRY, HUD_ENTRY, FUSE_ENTRY)
MARKER = "RESTRICTED_LOCAL_TWINE_VISIBLE_KEY"
PATCH_MARKERS = {
    PETS_ENTRY: "[ACT-DIAG] enter:start",
    HUD_ENTRY: "[ACT-DIAG] raw-switch HpUIComponent",
    FUSE_ENTRY: "[ACT-DIAG] raw-switch HpFuseUIComponent",
}


class SourcePatchError(RuntimeError):
    pass


def _replace_once(source, old, new, label):
    count = source.count(old)
    if count != 1:
        raise SourcePatchError(f"Expected one {label}, found {count}")
    return source.replace(old, new, 1)


def _patch_pets(source):
    source = _replace_once(
        source,
        'local ClientPetsComponent = class.Component("ClientPetsComponent")\n',
        'local ClientPetsComponent = class.Component("ClientPetsComponent")\n'
        'local RESTRICTED_LOCAL_TWINE_VISIBLE_KEY = 127\n'
        'local restrictedTwineLogger = LoggerManager.getLogger("ACT-DIAG")\n'
        'restrictedTwineLogger:error("[ACT-DIAG] module ClientPetsComponent")\n',
        "component declaration",
    )

    ctor_tail = '''\tself.clientSocialBossHatredMap = {}\nend\n\nfunction ClientPetsComponent:getPetActivityDispatching(petInfo)'''
    helpers = '''\tself.clientSocialBossHatredMap = {}\nend\n\nfunction ClientPetsComponent:isRestrictedLocalTwining()\n\treturn self._restrictedLocalTwineProxy ~= nil\nend\n\nfunction ClientPetsComponent:shouldUseRestrictedLocalTwining()\n\treturn self:isForbidControlPet() or self:checkArkSceneState()\nend\n\nfunction ClientPetsComponent:canEnterRestrictedLocalTwining()\n\tif pg.game.social.interactGestureComponent:checkInteractGesturePlaying() or self.invasionInputDisabled or not self:checkPetControlUnlock() or self:isInCatchMode() then\n\t\treturn false\n\tend\n\n\treturn true\nend\n\nfunction ClientPetsComponent:enterRestrictedLocalTwining()\n\trestrictedTwineLogger:error("[ACT-DIAG] enter:start")\n\n\tlocal restrictedExcludeStates = {\n\t\t[Const.ARK_STATE_NAME] = true\n\t}\n\n\tif not self.isMainPlayer or self:isRestrictedLocalTwining() or not self:shouldUseRestrictedLocalTwining() then\n\t\trestrictedTwineLogger:error("[ACT-DIAG] enter:blocked-player")\n\n\t\treturn false\n\tend\n\n\tif not pg.game.controller:isInControlMainPlayer() or self:isControllingPet() or self:isControllingEgg() or self.clientExploreEntId then\n\t\trestrictedTwineLogger:error("[ACT-DIAG] enter:blocked-controller")\n\n\t\treturn false\n\tend\n\n\tif self:isInCatchMode() or not self:checkCanControlPet(true) or not self:checkStatus(ConflictTypes.CT_CONTROL_PET, true, restrictedExcludeStates) then\n\t\trestrictedTwineLogger:error("[ACT-DIAG] enter:blocked-state")\n\n\t\treturn false\n\tend\n\n\tlocal petEntity = self:getCurPetEntity()\n\n\tif not petEntity or not petEntity:checkStatus(ConflictTypes.CT_BE_CONTROL_PET, true, restrictedExcludeStates) then\n\t\trestrictedTwineLogger:error("[ACT-DIAG] enter:blocked-pet")\n\n\t\treturn false\n\tend\n\n\tif not self:isInCombat() and not self:checkCanSwitchToTargetWithEnoughSpace(petEntity, self, true) then\n\t\trestrictedTwineLogger:error("[ACT-DIAG] enter:blocked-space")\n\n\t\treturn false\n\tend\n\n\tlocal virtualEntityUtils = require("Utils.ClientVirtualEntityUtils")\n\tlocal proxy = virtualEntityUtils.createPetVirtualEntityWithPetId(petEntity.id, true)\n\tlocal anchor = CSEntityManager:GetPositionAgentByActorId(self.actorId)\n\n\tif not proxy or not proxy.eModel or not anchor then\n\t\trestrictedTwineLogger:error("[ACT-DIAG] enter:blocked-proxy")\n\n\t\tif proxy then\n\t\t\tClientUtils.safeDestroy(proxy)\n\t\tend\n\n\t\treturn false\n\tend\n\n\tproxy:setModelLayer(ClientConst.LayerDefine.LAYER_PET)\n\tproxy.eModel.enableCameraHitCheck = false\n\tproxy.eModel:SetTransformParent(anchor, false)\n\tproxy.eModel:SetTransformLocalPosition()\n\tproxy.eModel:SetTransformLocalRotation(0, 0, 0, 1)\n\tproxy.eModel:SetTransformLocalScale()\n\tproxy:playDefaultAnimation(true)\n\n\tself._restrictedLocalTwineProxy = proxy\n\tself._restrictedLocalTwinePetId = petEntity.id\n\n\tself:setModelVisible(RESTRICTED_LOCAL_TWINE_VISIBLE_KEY, false)\n\tpetEntity:setModelVisible(RESTRICTED_LOCAL_TWINE_VISIBLE_KEY, false)\n\n\trestrictedTwineLogger:error("[ACT-DIAG] enter:success")\n\n\treturn true\nend\n\nfunction ClientPetsComponent:exitRestrictedLocalTwining(petEntity)\n\tlocal proxy = self._restrictedLocalTwineProxy\n\tlocal petId = self._restrictedLocalTwinePetId\n\n\tif not proxy and not petId then\n\t\treturn false\n\tend\n\n\tself._restrictedLocalTwineProxy = nil\n\tself._restrictedLocalTwinePetId = nil\n\n\tself:setModelVisible(RESTRICTED_LOCAL_TWINE_VISIBLE_KEY, true)\n\n\tpetEntity = petEntity or petId and pg.getEntity(petId)\n\n\tif petEntity then\n\t\tpetEntity:setModelVisible(RESTRICTED_LOCAL_TWINE_VISIBLE_KEY, true)\n\tend\n\n\tif proxy then\n\t\tClientUtils.safeDestroy(proxy)\n\tend\n\n\treturn true\nend\n\nfunction ClientPetsComponent:getPetActivityDispatching(petInfo)'''
    source = _replace_once(source, ctor_tail, helpers, "local-twining helpers")

    replacements = (
        (
            'function ClientPetsComponent:preDestroy()\n\tif self.petSwitchAnim then',
            'function ClientPetsComponent:preDestroy()\n\tself:exitRestrictedLocalTwining()\n\n\tif self.petSwitchAnim then',
            "preDestroy cleanup",
        ),
        (
            'function ClientPetsComponent:EVENT_OnTeleport(pos)\n\tif self.petSwitchAnim then',
            'function ClientPetsComponent:EVENT_OnTeleport(pos)\n\tself:exitRestrictedLocalTwining()\n\n\tif self.petSwitchAnim then',
            "teleport cleanup",
        ),
        (
            'function ClientPetsComponent:onPetDestroy(petEnt)\n\tif self.petSwitchAnim',
            'function ClientPetsComponent:onPetDestroy(petEnt)\n\tif petEnt and petEnt.id == self._restrictedLocalTwinePetId then\n\t\tself:exitRestrictedLocalTwining(petEnt)\n\tend\n\n\tif self.petSwitchAnim',
            "pet destruction cleanup",
        ),
        (
            'function ClientPetsComponent:EVENT_EnterScene()\n\tif self.isMainPlayer then',
            'function ClientPetsComponent:EVENT_EnterScene()\n\tself:exitRestrictedLocalTwining()\n\n\tif self.isMainPlayer then',
            "scene entry cleanup",
        ),
        (
            'function ClientPetsComponent:EVENT_ResetScene()\n\tif self.isMainPlayer then',
            'function ClientPetsComponent:EVENT_ResetScene()\n\tself:exitRestrictedLocalTwining()\n\n\tif self.isMainPlayer then',
            "scene reset cleanup",
        ),
        (
            'function ClientPetsComponent:EVENT_ResetAllStateByEscape()\n\tself:breakSwitchToExploreEnt()',
            'function ClientPetsComponent:EVENT_ResetAllStateByEscape()\n\tself:exitRestrictedLocalTwining()\n\tself:breakSwitchToExploreEnt()',
            "escape reset cleanup",
        ),
        (
            'function ClientPetsComponent:onCurCombatPetIdChange(old, new)\n\tself:updateFollowingPhantomList()',
            'function ClientPetsComponent:onCurCombatPetIdChange(old, new)\n\tif self._restrictedLocalTwinePetId and self._restrictedLocalTwinePetId ~= new then\n\t\tself:exitRestrictedLocalTwining()\n\tend\n\n\tself:updateFollowingPhantomList()',
            "combat-pet change cleanup",
        ),
        (
            'function ClientPetsComponent:onControlStateChange(old, new)\n\tfacade:SendMessageCommand',
            'function ClientPetsComponent:onControlStateChange(old, new)\n\tif old ~= new then\n\t\tself:exitRestrictedLocalTwining()\n\tend\n\n\tfacade:SendMessageCommand',
            "control-state change cleanup",
        ),
    )
    for old, new, label in replacements:
        source = _replace_once(source, old, new, label)
    return source


def _patch_hud(source, component):
    logger_decl = f'local logger = require("Core.Log.LoggerManager").getLogger("{component}")\n'
    source = _replace_once(
        source,
        logger_decl,
        logger_decl + f'logger:error("[ACT-DIAG] module {component}")\n',
        f"{component} diagnostic logger",
    )

    binding = '''\tfunction switchPetBinding.luaTrigger(inputInfo)\n\t\tif inputInfo.phase == "Performed" then\n\t\t\tself:shapeShifting()\n\t\tend\n\tend\nend'''
    patched_binding = f'''\tfunction switchPetBinding.luaTrigger(inputInfo)\n\t\tif inputInfo.phase == "Performed" then\n\t\t\tlogger:error("[ACT-DIAG] hud-switch {component}")\n\t\t\tself:shapeShifting()\n\t\tend\n\tend\n\n\tlocal rawSwitchBinding = KeyBindingPro.GetOrAddKeyBindingByName(self.transform.gameObject, "restrictedLocalRawSwitch")\n\n\trawSwitchBinding.isVirtual = true\n\trawSwitchBinding.actionPath = "Bind/SwitchPet"\n\trawSwitchBinding.priority = 11\n\n\tfunction rawSwitchBinding.luaTrigger(inputInfo)\n\t\tif inputInfo.phase == "Performed" then\n\t\t\tlogger:error("[ACT-DIAG] raw-switch {component}")\n\t\tend\n\tend\nend'''
    source = _replace_once(source, binding, patched_binding, f"{component} diagnostic binding")

    shape = f'''function {component}:shapeShifting()\n\tif not ClientUtils.checkLinkedCondition() then\n\t\treturn\n\tend'''
    patched_shape = f'''function {component}:shapeShifting()\n\tlogger:error("[ACT-DIAG] shape {component}")\n\n\tif pg.me and pg.me:isRestrictedLocalTwining() then\n\t\treturn self:switchControlPet(Const.CLIENT_SWITCH_REASON.ManualSwitch)\n\tend\n\n\tif pg.me and pg.me:shouldUseRestrictedLocalTwining() then\n\t\tif not pg.me:canEnterRestrictedLocalTwining() then\n\t\t\treturn\n\t\tend\n\n\t\treturn self:switchControlPet(Const.CLIENT_SWITCH_REASON.ManualSwitch)\n\tend\n\n\tif not ClientUtils.checkLinkedCondition() then\n\t\treturn\n\tend'''
    source = _replace_once(source, shape, patched_shape, f"{component} local route")

    start = f'''function {component}:switchControlPet(clientSwitchReason)\n\tclientSwitchReason = clientSwitchReason or Const.CLIENT_SWITCH_REASON.Default\n\n\tif pg.me:isInCatchMode() then'''
    patched_start = f'''function {component}:switchControlPet(clientSwitchReason)\n\tclientSwitchReason = clientSwitchReason or Const.CLIENT_SWITCH_REASON.Default\n\n\tif pg.me:isRestrictedLocalTwining() then\n\t\treturn pg.me:exitRestrictedLocalTwining()\n\tend\n\n\tif pg.me:isInCatchMode() then'''
    source = _replace_once(source, start, patched_start, f"{component} local toggle")

    normal = '''\tif not pg.me:isControllingPet() then\n\t\treturn pg.me:requestSwitchToPet(clientSwitchReason)'''
    local_branch = '''\tif pg.me:shouldUseRestrictedLocalTwining() then\n\t\treturn pg.me:enterRestrictedLocalTwining()\n\tend\n\n\tif not pg.me:isControllingPet() then\n\t\treturn pg.me:requestSwitchToPet(clientSwitchReason)'''
    return _replace_once(source, normal, local_branch, f"{component} restricted branch")


def patch_source_texts(sources):
    if set(sources) != set(ENTRIES):
        raise SourcePatchError("Expected exactly the three twining source entries")

    marker_states = {entry: PATCH_MARKERS[entry] in sources[entry] for entry in ENTRIES}
    if all(marker_states.values()):
        return dict(sources), {"state": "equal", "entries": list(ENTRIES)}
    if any(marker_states.values()):
        raise SourcePatchError("Partial local-twining source patch detected")

    patched = dict(sources)
    patched[PETS_ENTRY] = _patch_pets(patched[PETS_ENTRY])
    patched[HUD_ENTRY] = _patch_hud(patched[HUD_ENTRY], "HpUIComponent")
    patched[FUSE_ENTRY] = _patch_hud(patched[FUSE_ENTRY], "HpFuseUIComponent")
    return patched, {"state": "patched", "entries": list(ENTRIES)}
