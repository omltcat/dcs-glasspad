---DCS GlassPad module script for the F-16C Viper (F-16C_50).
---Exports the Data Entry Display (DED, 5x24 characters with inverse/big
---attributes) and the Integrated Control Panel (ICP) knob/switch states.
---
---DCS details used here (verified against Mods/aircraft/F-16C):
---  * DED text comes from list_indication(6) (element names like "ALOW label").
---  * DED element positions/x/y/color come from a static layout table, since
---    list_indication() only exposes names and text, never screen coordinates.
---  * ICP switches and knobs are read from device 0 draw arguments 186..193.
---    Buttons are momentary and need no feedback (they are shown pressed from
---    local touch state on the frontend).

local MODULE_ID = "f16c"

---DCS indicator index passed to list_indication() for the DED.
local DED_INDICATOR = 6
---Device used for get_argument_value() reads (device 0 = main panel).
local MAIN_DEVICE_ID = 0

local DED_COLS = 24
local DED_ROWS = 5

---ICP draw arguments on device 0 (see Cockpit/Scripts/clickabledata.lua).
---Buttons are not listed: they are momentary and not rendered from DCS state.
local ICP_ARG_IDS = {
    drift = 186,      -- DRIFT C/O - NORM - WARN RESET switch  (-1 / 0 / 1)
    flir_gain = 189,  -- FLIR GAIN / LVL / AUTO switch        (-1 / 0 / 1)
    sym = 190,        -- HUD symbology brightness knob         (0..1)
    brt = 191,        -- HUD raster intensity knob             (0..1)
    ret_depr = 192,   -- Reticle depression knob               (0..1)
    cont = 193,       -- HUD raster contrast knob              (0..1)
}

---Static DED element layout derived from DCS-BIOS F_16C_DED.lua (GPL-3.0,
---https://github.com/DCS-Skunkworks/dcs-bios). Each line is one render
---candidate: name<TAB>x<TAB>y<TAB>color<TAB>pages ("+" separated).
---color: "" normal, "i" inverse video, "B" big. x/y are 1-based columns/rows.
local DED_LAYOUT_DATA = [==[ACAL_ALEV	9	3		A_CAL_MAN
ACAL_ALT_DELTA	9	4		A_CAL_MAN
ACAL_ALT_DELTA_label	3	4		A_CAL_MAN
ACAL_ALT_label	15	1		A_CAL_MAN
ACAL_AUTO_Sensors	13	1		A_CAL_AUTO
ACAL_AUTO_Sensors_inv	13	1	i	A_CAL_AUTO
ACAL_MODE	9	2		A_CAL_MAN
ACAL_POS_DELTA	9	5		A_CAL_MAN
ACAL_POS_DELTA_label	3	5		A_CAL_MAN
ACAL_SelectedSensors	9	1		A_CAL_MAN
ACAL_SelectedSensors_inv	9	1	i	A_CAL_MAN
ACAL_SENSORS	2	1		A_CAL_MAN
Active Frequency or Channe	3	2		COM_2
Active Frequency or Channel	3	2		COM_1
Active Mode 3 Code	10	5		CNI
AG DL lbl	8	1		AG_DL
ALOW label	11	1		ALOW
Angles	11	1		HARM
Asterisks on Band_lhs	18	5	i	COM_1+COM_2
Asterisks on Band_rhs	21	5	i	COM_1+COM_2
Asterisks on CS Name_lhs	11	2	i	LINK16
Asterisks on CS Name_rhs	14	2	i	LINK16
Asterisks on CS Number_lhs	16	2	i	LINK16
Asterisks on CS Number_rhs	19	2	i	LINK16
Asterisks on ETR_lhs	9	2	i	NET_STATUS
Asterisks on ETR_rhs	13	2	i	NET_STATUS
Asterisks on FC_lhs	6	2	i	LINK16
Asterisks on FC_rhs	10	2	i	LINK16
Asterisks on FL_lhs	16	3	i	LINK16
Asterisks on FL_rhs	20	3	i	LINK16
Asterisks on IPF_lhs	14	2	i	NET_STATUS
Asterisks on IPF_rhs	24	2	i	NET_STATUS
Asterisks on MC_lhs	6	3	i	LINK16
Asterisks on MC_rhs	10	3	i	LINK16
Asterisks on NTR_lhs	9	4	i	NET_STATUS
Asterisks on NTR_rhs	13	4	i	NET_STATUS
Asterisks on Own_lhs	22	3	i	LINK16_STN
Asterisks on Own_rhs	24	3	i	LINK16_STN
Asterisks on PresetChannel_lhs	7	4	i	COM_1+COM_2
Asterisks on PresetChannel_rhs	10	4	i	COM_1+COM_2
Asterisks on PresetFrequency_lhs	5	5	i	COM_1+COM_2
Asterisks on PresetFrequency_rhs	12	5	i	COM_1+COM_2
Asterisks on RESET_lhs	6	4	i	NAV_COMMANDS
Asterisks on RESET_rhs	18	4	i	NAV_COMMANDS
Asterisks on SC_lhs	6	4	i	LINK16
Asterisks on SC_rhs	10	4	i	LINK16
Asterisks on Scratchpad_lhs	14	3	i	COM_1+COM_2
Asterisks on Scratchpad_lhs	16	3	i	INS_INFLT_ALGN
Asterisks on Scratchpad_lhs	12	4	i	NAV_STATUS
Asterisks on Scratchpad_rhs	21	3	i	COM_1+COM_2+INS_INFLT_ALGN
Asterisks on Scratchpad_rhs	15	4	i	NAV_STATUS
Asterisks on STN TDOA_1_lhs	2	2	i	LINK16_STN
Asterisks on STN TDOA_1_rhs	4	2	i	LINK16_STN
Asterisks on STN TDOA_2_lhs	2	3	i	LINK16_STN
Asterisks on STN TDOA_2_rhs	4	3	i	LINK16_STN
Asterisks on STN TDOA_3_lhs	2	4	i	LINK16_STN
Asterisks on STN TDOA_3_rhs	4	4	i	LINK16_STN
Asterisks on STN TDOA_4_lhs	2	5	i	LINK16_STN
Asterisks on STN TDOA_4_rhs	4	5	i	LINK16_STN
Asterisks on STN TDOA_5_lhs	12	2	i	LINK16_STN
Asterisks on STN TDOA_5_rhs	14	2	i	LINK16_STN
Asterisks on STN TDOA_6_lhs	12	3	i	LINK16_STN
Asterisks on STN TDOA_6_rhs	14	3	i	LINK16_STN
Asterisks on STN TDOA_7_lhs	12	4	i	LINK16_STN
Asterisks on STN TDOA_7_rhs	14	4	i	LINK16_STN
Asterisks on STN TDOA_8_lhs	12	5	i	LINK16_STN
Asterisks on STN TDOA_8_rhs	14	5	i	LINK16_STN
Asterisks on STN_1_lhs	4	2	i	LINK16_STN
Asterisks on STN_1_rhs	10	2	i	LINK16_STN
Asterisks on STN_2_lhs	4	3	i	LINK16_STN
Asterisks on STN_2_rhs	10	3	i	LINK16_STN
Asterisks on STN_3_lhs	4	4	i	LINK16_STN
Asterisks on STN_3_rhs	10	4	i	LINK16_STN
Asterisks on STN_4_lhs	4	5	i	LINK16_STN
Asterisks on STN_4_rhs	10	5	i	LINK16_STN
Asterisks on STN_5_lhs	14	2	i	LINK16_STN
Asterisks on STN_5_rhs	20	2	i	LINK16_STN
Asterisks on STN_6_lhs	14	3	i	LINK16_STN
Asterisks on STN_6_rhs	20	3	i	LINK16_STN
Asterisks on STN_7_lhs	14	4	i	LINK16_STN
Asterisks on STN_7_rhs	20	4	i	LINK16_STN
Asterisks on STN_8_lhs	14	5	i	LINK16_STN
Asterisks on STN_8_rhs	20	5	i	LINK16_STN
Asterisks on SYNC_lhs	9	5	i	NET_STATUS
Asterisks on SYNC_rhs	16	5	i	NET_STATUS
Asterisks on TIME_lhs	9	3	i	NET_STATUS
Asterisks on TIME_rhs	18	3	i	NET_STATUS
Asterisks on XMT_lhs	16	4	i	LINK16
Asterisks on XMT_rhs	21	4	i	LINK16
Asterisks on ZEROIZE_lhs	6	5	i	NAV_COMMANDS
Asterisks on ZEROIZE_rhs	18	5	i	NAV_COMMANDS
Asterisks_ACAL_SelectedMode_lhs	8	2	i	A_CAL_MAN
Asterisks_ACAL_SelectedMode_rhs	13	2	i	A_CAL_MAN
Asterisks_ACAL_SENSORS_lhs	8	1	i	A_CAL_MAN
Asterisks_ACAL_SENSORS_rhs	13	1	i	A_CAL_MAN
Asterisks_AUTO_lhs	12	1	i	A_CAL_AUTO
Asterisks_AUTO_rhs	17	1	i	A_CAL_AUTO
Asterisks_AZ_ELAZ_EL_lhs	2	3	i	HMCS_ALIGN
Asterisks_AZ_ELAZ_EL_rhs	8	3	i	HMCS_ALIGN
Asterisks_BRG_lhs	8	4	i	DEST_OA1+DEST_OA2
Asterisks_BRG_rhs	15	4	i	DEST_OA1+DEST_OA2
Asterisks_CKPT_BLANK_lhs	2	3	i	HMCS_DISPLAY
Asterisks_CKPT_BLANK_rhs	12	3	i	HMCS_DISPLAY
Asterisks_CNVRT_lhs	18	2	i	DEST_UTM_DIR
Asterisks_CNVRT_rhs	24	2	i	DEST_UTM_DIR
Asterisks_COARSE_lhs	2	2	i	HMCS_ALIGN
Asterisks_COARSE_rhs	9	2	i	HMCS_ALIGN
Asterisks_DECLUTTER_lhs	12	4	i	HMCS_DISPLAY
Asterisks_DECLUTTER_rhs	18	4	i	HMCS_DISPLAY
Asterisks_DES_TOS_lhs	12	3	i	CRUS_TOS
Asterisks_DES_TOS_rhs	22	3	i	CRUS_TOS
Asterisks_EAST/NORTH_lhs	12	4	i	DEST_UTM_DIR
Asterisks_EAST/NORTH_rhs	24	4	i	DEST_UTM_DIR
Asterisks_ELEV_lhs	16	3	i	A_CAL_MAN
Asterisks_ELEV_lhs	8	4	i	DEST_DIR
Asterisks_ELEV_lhs	8	5	i	DEST_OA1+DEST_OA2
Asterisks_ELEV_lhs	12	5	i	DEST_UTM_DIR
Asterisks_ELEV_rhs	24	3	i	A_CAL_MAN
Asterisks_ELEV_rhs	16	4	i	DEST_DIR
Asterisks_ELEV_rhs	17	5	i	DEST_OA1+DEST_OA2
Asterisks_ELEV_rhs	20	5	i	DEST_UTM_DIR
Asterisks_FIX_SENSORS_lhs	11	1	i	FIX
Asterisks_FIX_SENSORS_rhs	16	1	i	FIX
Asterisks_GRID_DIGIT_lhs	12	2	i	DEST_UTM_DIR
Asterisks_GRID_DIGIT_rhs	16	2	i	DEST_UTM_DIR
Asterisks_GRID_SYMBOL_lhs	12	2	i	DEST_UTM_DIR
Asterisks_GRID_SYMBOL_rhs	16	2	i	DEST_UTM_DIR
Asterisks_HOME_STPT_NUM_lhs	12	2	i	CRUS_HOME
Asterisks_HOME_STPT_NUM_rhs	18	2	i	CRUS_HOME
Asterisks_HUD_BLANK_lhs	2	2	i	HMCS_DISPLAY
Asterisks_HUD_BLANK_rhs	11	2	i	HMCS_DISPLAY
Asterisks_LAT_lhs	8	2	i	DEST_DIR
Asterisks_LAT_rhs	21	2	i	DEST_DIR
Asterisks_lhs	16	3	i	NAV_COMMANDS
Asterisks_LON_lhs	8	3	i	DEST_DIR
Asterisks_LON_rhs	21	3	i	DEST_DIR
Asterisks_NUM_STEERPOINT_lhs	12	1	i	DEST_DIR+DEST_UTM_DIR
Asterisks_NUM_STEERPOINT_lhs	11	1	i	DEST_OA1+DEST_OA2
Asterisks_NUM_STEERPOINT_rhs	16	1	i	DEST_DIR+DEST_UTM_DIR
Asterisks_NUM_STEERPOINT_rhs	15	1	i	DEST_OA1+DEST_OA2
Asterisks_on_DATE_lhs	13	5	i	TIME
Asterisks_on_DATE_rhs	22	5	i	TIME
Asterisks_on_DELTA_TOS_lhs	12	4	i	TIME
Asterisks_on_DELTA_TOS_rhs	22	4	i	TIME
Asterisks_on_HACK_lhs	13	3	i	TIME
Asterisks_on_HACK_rhs	22	3	i	TIME
Asterisks_on_LAT_Scratchpad_lhs	7	2	i	INS
Asterisks_on_LAT_Scratchpad_rhs	18	2	i	INS
Asterisks_on_LNG_Scratchpad_lhs	7	3	i	INS
Asterisks_on_LNG_Scratchpad_rhs	18	3	i	INS
Asterisks_on_MAGV_Mode_lhs	13	1	i	MAGV
Asterisks_on_MAGV_Mode_rhs	18	1	i	MAGV
Asterisks_on_MAGV_Scratchpad_lhs	9	3	i	MAGV
Asterisks_on_MAGV_Scratchpad_rhs	16	3	i	MAGV
Asterisks_on_SALT_Scratchpad_lhs	8	4	i	INS
Asterisks_on_SALT_Scratchpad_rhs	16	4	i	INS
Asterisks_on_SYSTEM_lhs	13	2	i	TIME
Asterisks_on_SYSTEM_rhs	22	2	i	TIME
Asterisks_on_THDG_Scratchpad_lhs	7	5	i	INS
Asterisks_on_THDG_Scratchpad_rhs	14	5	i	INS
Asterisks_rhs	21	3	i	NAV_COMMANDS
Asterisks_RNG_lhs	8	3	i	DEST_OA1+DEST_OA2
Asterisks_RNG_MODE_lhs	13	1	i	CRUS_EDR+CRUS_HOME+CRUS_RNG
Asterisks_RNG_MODE_rhs	17	1	i	CRUS_EDR+CRUS_RNG
Asterisks_RNG_MODE_rhs	18	1	i	CRUS_HOME
Asterisks_RNG_rhs	17	3	i	DEST_OA1+DEST_OA2
Asterisks_ROLL_lhs	2	4	i	HMCS_ALIGN
Asterisks_ROLL_rhs	7	4	i	HMCS_ALIGN
Asterisks_RWR_DISPLAY_lhs	12	5	i	HMCS_DISPLAY
Asterisks_RWR_DISPLAY_rhs	16	5	i	HMCS_DISPLAY
Asterisks_SQUARE_lhs	12	3	i	DEST_UTM_DIR
Asterisks_SQUARE_rhs	15	3	i	DEST_UTM_DIR
Asterisks_SQUARE2_lhs	12	3	i	DEST_UTM_DIR
Asterisks_SQUARE2_rhs	15	3	i	DEST_UTM_DIR
Asterisks_STPT_NUMBER_lhs	10	2	i	FIX
Asterisks_STPT_NUMBER_rhs	14	2	i	FIX
Asterisks_T1_lhs	18	1	i	HARM
Asterisks_T1_lhs	3	2	i	HTS_MAN
Asterisks_T1_rhs	22	1	i	HARM
Asterisks_T1_rhs	8	2	i	HTS_MAN
Asterisks_T2_lhs	18	2	i	HARM
Asterisks_T2_lhs	3	3	i	HTS_MAN
Asterisks_T2_rhs	22	2	i	HARM
Asterisks_T2_rhs	8	3	i	HTS_MAN
Asterisks_T3_lhs	18	3	i	HARM
Asterisks_T3_lhs	3	4	i	HTS_MAN
Asterisks_T3_rhs	22	3	i	HARM
Asterisks_T3_rhs	8	4	i	HTS_MAN
Asterisks_T4_lhs	18	4	i	HARM
Asterisks_T4_lhs	3	5	i	HTS_MAN
Asterisks_T4_rhs	22	4	i	HARM
Asterisks_T4_rhs	8	5	i	HTS_MAN
Asterisks_T5_lhs	18	5	i	HARM
Asterisks_T5_lhs	12	2	i	HTS_MAN
Asterisks_T5_rhs	22	5	i	HARM
Asterisks_T5_rhs	17	2	i	HTS_MAN
Asterisks_T6_lhs	12	3	i	HTS_MAN
Asterisks_T6_rhs	17	3	i	HTS_MAN
Asterisks_T7_lhs	12	4	i	HTS_MAN
Asterisks_T7_rhs	17	4	i	HTS_MAN
Asterisks_T8_lhs	12	5	i	HTS_MAN
Asterisks_T8_rhs	17	5	i	HTS_MAN
Asterisks_TOS_lhs	8	5	i	DEST_DIR
Asterisks_TOS_MODE_lhs	13	1	i	CRUS_TOS
Asterisks_TOS_MODE_rhs	17	1	i	CRUS_TOS
Asterisks_TOS_rhs	18	5	i	DEST_DIR
ATP LASER MODE AA	14	4		LASER
ATP LASER MODE AG	2	4		LASER
ATP LASER MODE Asteriscs AA_lhs	18	4	i	LASER
ATP LASER MODE Asteriscs AA_rhs	23	4	i	LASER
ATP LASER MODE Asteriscs AG_lhs	6	4	i	LASER
ATP LASER MODE Asteriscs AG_rhs	11	4	i	LASER
ATP LASER MODE VALUE AA	19	4		LASER
ATP LASER MODE VALUE AA_inv	19	4	i	LASER
ATP LASER MODE VALUE AG	7	4		LASER
ATP LASER MODE VALUE AG_inv	7	4	i	LASER
AUTO_ACAL	2	1		A_CAL_AUTO
BACKUP label	10	3		IFF_BACKUP
BACKUP lbl	3	4		T_ILS_BACKUP
Bandwidth	19	5		COM_1+COM_2
Bandwidth_inv	19	5	i	COM_1+COM_2
BINGO Asterisks_lhs	11	3	i	BINGO
BINGO Asterisks_rhs	20	3	i	BINGO
BINGO IncDecSymbol	24	1		BINGO
BINGO label	10	1		BINGO
BINGO Scratchpad	12	3		BINGO
BINGO Scratchpad_inv	12	3	i	BINGO
BINGO STPT Num	21	1		BINGO
BRG	9	4		DEST_OA1+DEST_OA2
BRG_inv	9	4	i	DEST_OA1+DEST_OA2
BULL POINT LABEL	7	2		BULLSEYE
BULLSEYE IncDecSymbol	17	2		BULLSEYE
BULLSEYE LABEL	7	1		BULLSEYE
BULLSEYE LABEL Asteriscs_lhs	6	1	i	BULLSEYE
BULLSEYE LABEL Asteriscs_rhs	15	1	i	BULLSEYE
BULLSEYE LABEL_inv	7	1	i	BULLSEYE
BULLSEYE NUMBER	13	2		BULLSEYE
BULLSEYE NUMBER_inv	13	2	i	BULLSEYE
BULLSEYE SEQUENCE Asteriscs_lhs	12	2	i	BULLSEYE
BULLSEYE SEQUENCE Asteriscs_rhs	16	2	i	BULLSEYE
CallSign Name char1	12	2		LINK16
CallSign Name char1_inv	12	2	i	LINK16
CallSign Name char2	13	2		LINK16
CallSign Name char2_inv	13	2	i	LINK16
CallSign Number	17	2		LINK16
CallSign Number_inv	17	2	i	LINK16
CARA ALOW Asterisks_lhs	15	3	i	ALOW
CARA ALOW Asterisks_rhs	23	3	i	ALOW
CARA ALOW label	4	3		ALOW
CARA ALOW Scratchpad	16	3		ALOW
CARA ALOW Scratchpad_inv	16	3	i	ALOW
CMDS_BI_Asterisks_lhs	10	3	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BI_Asterisks_rhs	17	3	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BI_lbl	7	3		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BI_Scratchpad	11	3		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BI_Scratchpad_inv	11	3	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BINGO_Asterisks_lhs	19	5	i	CMDS_BINGO
CMDS_BINGO_Asterisks_rhs	23	5	i	CMDS_BINGO
CMDS_BINGO_label	6	1		CMDS_BINGO
CMDS_BINGO_lbl	12	5		CMDS_BINGO
CMDS_BINGO_value	20	5		CMDS_BINGO
CMDS_BINGO_value_inv	20	5	i	CMDS_BINGO
CMDS_BQ_Asterisks_lhs	10	2	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BQ_Asterisks_rhs	13	2	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BQ_lbl	7	2		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BQ_Scratchpad	11	2		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_BQ_Scratchpad_inv	11	2	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_CH_Asterisks_lhs	7	2	i	CMDS_BINGO
CMDS_CH_Asterisks_rhs	10	2	i	CMDS_BINGO
CMDS_CH_lbl	3	2		CMDS_BINGO
CMDS_CH_Scratchpad	8	2		CMDS_BINGO
CMDS_CH_Scratchpad_inv	8	2	i	CMDS_BINGO
CMDS_CHAFF_label	3	1		CMDS_CHAFF
CMDS_FDBK_Asterisks_lhs	19	3	i	CMDS_BINGO
CMDS_FDBK_Asterisks_rhs	23	3	i	CMDS_BINGO
CMDS_FDBK_lbl	12	3		CMDS_BINGO
CMDS_FDBK_value	20	3		CMDS_BINGO
CMDS_FDBK_value_inv	20	3	i	CMDS_BINGO
CMDS_FL_Asterisks_lhs	7	3	i	CMDS_BINGO
CMDS_FL_Asterisks_rhs	10	3	i	CMDS_BINGO
CMDS_FL_lbl	3	3		CMDS_BINGO
CMDS_FL_Scratchpad	8	3		CMDS_BINGO
CMDS_FL_Scratchpad_inv	8	3	i	CMDS_BINGO
CMDS_FLARE_label	3	1		CMDS_FLARE
CMDS_O1_Asterisks_lhs	7	4	i	CMDS_BINGO
CMDS_O1_Asterisks_rhs	10	4	i	CMDS_BINGO
CMDS_O1_lbl	3	4		CMDS_BINGO
CMDS_O1_Scratchpad	8	4		CMDS_BINGO
CMDS_O1_Scratchpad_inv	8	4	i	CMDS_BINGO
CMDS_O2_Asterisks_lhs	7	5	i	CMDS_BINGO
CMDS_O2_Asterisks_rhs	10	5	i	CMDS_BINGO
CMDS_O2_lbl	3	5		CMDS_BINGO
CMDS_O2_Scratchpad	8	5		CMDS_BINGO
CMDS_O2_Scratchpad_inv	8	5	i	CMDS_BINGO
CMDS_OTHER1_label	3	1		CMDS_OTHER_1
CMDS_OTHER2_label	3	1		CMDS_OTHER_2
CMDS_Prog_IncDecSymbol	24	1		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_Prog_label	16	1		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_REQCTR_Asterisks_lhs	19	4	i	CMDS_BINGO
CMDS_REQCTR_Asterisks_rhs	23	4	i	CMDS_BINGO
CMDS_REQCTR_lbl	12	4		CMDS_BINGO
CMDS_REQCTR_value	20	4		CMDS_BINGO
CMDS_REQCTR_value_inv	20	4	i	CMDS_BINGO
CMDS_Selected_Program	22	1		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SI_Asterisks_lhs	10	5	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SI_Asterisks_rhs	17	5	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SI_lbl	7	5		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SI_Scratchpad	11	5		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SI_Scratchpad_inv	11	5	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SQ_Asterisks_lhs	10	4	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SQ_Asterisks_rhs	13	4	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SQ_lbl	7	4		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SQ_Scratchpad	11	4		CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
CMDS_SQ_Scratchpad_inv	11	4	i	CMDS_CHAFF+CMDS_COMMON+CMDS_FLARE+CMDS_OTHER_1+CMDS_OTHER_2
Code Group State	23	1		IFF_MAIN_TIM
COM 1 Mode	6	1		COM_1
COM 1 Mode	9	1		COM_1_GUARD
COM 1 Power Status	14	1		COM_1_GUARD
COM 2 Mode	9	1		COM_2
COM 2 Receiver Band	9	3		COM_2_GUARD
COM 2 Receiver Mode	14	1		COM_2_GUARD
COMM lbl	13	2		AG_DL
COMM lbl	14	2		INTRAFLIGHT
COMM status	18	2		AG_DL
COMM status	19	2		INTRAFLIGHT
CRUS_MODE	8	1		CRUS_COMMON+CRUS_EDR+CRUS_HOME+CRUS_RNG+CRUS_TOS
DATA lbl	13	3		AG_DL
DATA lbl	14	3		INTRAFLIGHT
DATA status	18	3		AG_DL
DATA status	19	3		INTRAFLIGHT
DATE_FORMAT_label	3	5		TIME
DATE_value	14	5		TIME
DATE_value_inv	14	5	i	TIME
DAYS label	17	4		NAV_STATUS
Default Value Indication	12	2		CNI
DELTA	14	3		FIX
DELTA_ALT	17	4		A_CAL_MAN
DELTA_POS	17	5		A_CAL_MAN
DELTA_TOS_label	2	4		TIME
DELTA_TOS_value	13	4		TIME
DELTA_TOS_value_inv	13	4	i	TIME
DEST_DIR	3	1		DEST_DIR
DEST_DIR_SelectedSteerpoint	13	1		DEST_DIR
DEST_DIR_SelectedSteerpoint_inv	13	1	i	DEST_DIR
DEST_DIR_STPT_IncDecSymbol	17	1		DEST_DIR
DEST_ELEV	3	4		DEST_DIR
DEST_LAT	4	2		DEST_DIR
DEST_LON	4	3		DEST_DIR
DEST_OA1	3	1		DEST_OA1
DEST_OA1_BRG	4	4		DEST_OA1
DEST_OA1_ELEV	3	5		DEST_OA1
DEST_OA1_RNG	4	3		DEST_OA1
DEST_OA1_SelectedSteerpoint	12	1		DEST_OA1
DEST_OA1_SelectedSteerpoint_inv	12	1	i	DEST_OA1
DEST_OA1_STPT_IncDecSymbol	16	1		DEST_OA1
DEST_OA2	3	1		DEST_OA2
DEST_OA2_BRG	4	4		DEST_OA2
DEST_OA2_ELEV	3	5		DEST_OA2
DEST_OA2_RNG	4	3		DEST_OA2
DEST_OA2_SelectedSteerpoint	12	1		DEST_OA2
DEST_OA2_SelectedSteerpoint_inv	12	1	i	DEST_OA2
DEST_OA2_STPT_IncDecSymbol	16	1		DEST_OA2
DEST_TOS	4	5		DEST_DIR
DTS_ACCURACY_HPU_label	22	4		A_CAL_AUTO
DTS_ACCURACY_HPU_value	24	4		A_CAL_AUTO
DTS_ACCURACY_VPU_label	22	5		A_CAL_AUTO
DTS_ACCURACY_VPU_value	24	5		A_CAL_AUTO
DTS_STATUS_label	10	4		A_CAL_AUTO
DTS_STATUS_value	15	4		A_CAL_AUTO
EAST/NORTH	13	4		DEST_UTM_DIR
EAST/NORTH_inv	13	4	i	DEST_UTM_DIR
EDR_INS_SelectedSteerpoint	13	2		CRUS_EDR
EDR_INS_STPT_IncDecSymbol	17	2		CRUS_EDR
EDR_MODE	14	1		CRUS_EDR
EDR_MODE_inv	14	1	i	CRUS_EDR
EDR_OPT_MACH_label	4	4		CRUS_EDR
EDR_OPT_MACH_value	14	4		CRUS_EDR
EDR_STPT_NUM	8	2		CRUS_EDR
EDR_TO_BINGO_label	5	3		CRUS_EDR
EDR_TO_BINGO_value	14	3		CRUS_EDR
EDR_WIND_AT_ALTITUDE	8	5		CRUS_EDR
EDR_WIND_AT_ALTITUDE_Value	14	5		CRUS_EDR
ELEV	17	3		A_CAL_MAN
ELEV	9	4		DEST_DIR
ELEV	9	5		DEST_OA1+DEST_OA2
ELEV	13	5		DEST_UTM_DIR
ELEV_inv	17	3	i	A_CAL_MAN
ELEV_inv	9	4	i	DEST_DIR
ELEV_inv	9	5	i	DEST_OA1+DEST_OA2
ELEV_inv	13	5	i	DEST_UTM_DIR
Elevation	5	5		VIP+VRP
Elevation Asteriscs_lhs	10	5	i	VIP+VRP
Elevation Asteriscs_rhs	19	5	i	VIP+VRP
Elevation value	11	5		VIP+VRP
Elevation value_inv	11	5	i	VIP+VRP
EVENT - Time	19	4		IFF_MAIN_TIM
Event Occured	19	1		IFF_MAIN_POS+IFF_MAIN_STAT+IFF_MAIN_TIM
FC lbl	4	2		LINK16
FC value	7	2		LINK16
FC value_inv	7	2	i	LINK16
FILL lbl	3	4		AG_DL
FILL status	8	4		AG_DL
FILTER MODE label	4	3		NAV_COMMANDS
FILTER MODE value	17	3		NAV_COMMANDS
FIX_DELTA	4	3		FIX
FIX_SelectedSensors	12	1		FIX
FIX_SelectedSensors_inv	12	1	i	FIX
FIX_SENSORS	7	1		FIX
FIX_STPT	5	2		FIX
FL lbl	13	3		LINK16
FL status	17	3		LINK16
GPS ACCURACY label	5	5		FIX
GPS ACCURACY label	4	3		NAV_STATUS
GPS ACCURACY value	15	5		FIX
GPS ACCURACY value	15	3		NAV_STATUS
GPS TIME lbl	1	2		NET_STATUS
GPS TIME status	10	2		NET_STATUS
GPS_ACCURACY_label	4	3		A_CAL_AUTO
GPS_ACCURACY_value	15	3		A_CAL_AUTO
GPS_SYSTEM_label	1	2		TIME
GRID_DIGIT	13	2		DEST_UTM_DIR
GRID_DIGIT_inv	13	2	i	DEST_UTM_DIR
GRID_SYMBOL	15	2		DEST_UTM_DIR
GRID_SYMBOL_inv	15	2	i	DEST_UTM_DIR
Guard Label	13	3		COM_2_GUARD
Guard or Backup Frequency	11	5		COM_1_GUARD
Guard or Backup Status	10	3		COM_1_GUARD
Hack Time	16	4		CNI
HACK_IncDecSymbol	23	3		TIME
HACK_label	7	3		TIME
HACK_value	14	3		TIME
HACK_value_inv	14	3	i	TIME
HARM	2	1		HARM
HMCS_ALIGN_label	7	1		HMCS_ALIGN
HMCS_AZ_EL	3	3		HMCS_ALIGN
HMCS_AZ_EL_inv	3	3	i	HMCS_ALIGN
HMCS_CKPT_BLANK	3	3		HMCS_DISPLAY
HMCS_CKPT_BLANK_inv	3	3	i	HMCS_DISPLAY
HMCS_COARSE	3	2		HMCS_ALIGN
HMCS_COARSE_inv	3	2	i	HMCS_ALIGN
HMCS_DECLUTTER	3	4		HMCS_DISPLAY
HMCS_DECLUTTER_STATUS	17	4		HMCS_DISPLAY
HMCS_DISPLAY_label	7	1		HMCS_DISPLAY
HMCS_HUD_BLANK	3	2		HMCS_DISPLAY
HMCS_HUD_BLANK_inv	3	2	i	HMCS_DISPLAY
HMCS_ROLL	3	4		HMCS_ALIGN
HMCS_ROLL_inv	3	4	i	HMCS_ALIGN
HMCS_RWR_DISPLAY	3	5		HMCS_DISPLAY
HMCS_RWR_DISPLAY_STATUS	13	5		HMCS_DISPLAY
HOME_FUEL_REMANING	8	3		CRUS_HOME
HOME_FUEL_REMANING_Value	13	3		CRUS_HOME
HOME_INS_SelectedSteerpoint	13	2		CRUS_HOME
HOME_INS_SelectedSteerpoint_inv	13	2	i	CRUS_HOME
HOME_INS_STPT_IncDecSymbol	17	2		CRUS_HOME
HOME_MODE	14	1		CRUS_HOME
HOME_MODE_inv	14	1	i	CRUS_HOME
HOME_OPT_ALT_label	5	4		CRUS_HOME
HOME_OPT_ALT_value	14	4		CRUS_HOME
HOME_STPT_NUM	8	2		CRUS_HOME
HOME_WIND_AT_ALTITUDE	8	5		CRUS_HOME
HOME_WIND_AT_ALTITUDE_Value	14	5		CRUS_HOME
HTS	9	1		HTS_MAN
HTS	5	1		HTS_SEAD
HTS_ELEV	8	4		HTS_SEAD
HTS_ELEV_lbl	3	4		HTS_SEAD
HTS_LAT	8	2		HTS_SEAD
HTS_LAT_lbl	3	2		HTS_SEAD
HTS_LNG	8	3		HTS_SEAD
HTS_LNG_lbl	3	3		HTS_SEAD
HTS_TOT	8	5		HTS_SEAD
HTS_TOT_lbl	3	5		HTS_SEAD
IFF label	9	1		IFF_BACKUP
IFF label	2	1		IFF_MAIN_POS+IFF_MAIN_STAT+IFF_MAIN_TIM
IFF Modes Enabled	3	5		CNI
IFF Modes Label	2	5		CNI
IFF Power Status	6	1		IFF_MAIN_POS+IFF_MAIN_STAT+IFF_MAIN_TIM
IFF Status	13	1		IFF_BACKUP
IFF Switching	15	5		CNI
ILS CMD STRG	16	3		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS CMD STRG_inv	16	3	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS CRS Asterisks_lhs	17	5	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS CRS Asterisks_rhs	22	5	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS CRS Label	13	5		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS CRS Scratchpad	18	5		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS CRS Scratchpad_inv	18	5	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS FRQ Asterisks_lhs	17	4	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS FRQ Asterisks_rhs	24	4	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS FRQ Label	13	4		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS FRQ Scratchpad	18	4		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS FRQ Scratchpad_inv	18	4	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS Label	14	1		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
ILS Mode	19	1		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
IncDec Symbol	24	1		IFF_MAIN_POS+IFF_MAIN_TIM
INS_AlignSlash	12	1		INS
INS_AlignStatusCode	13	1		INS
INS_AlignTime	8	1		INS
INS_COMPASS_HDG_lbl	4	3		INS_INFLT_ALGN
INS_CompassHdgScratchpad	17	3		INS_INFLT_ALGN
INS_CompassHdgScratchpad_inv	17	3	i	INS_INFLT_ALGN
INS_FIX_NECESSARY_lbl	4	4		INS_INFLT_ALGN
INS_GS_lbl	17	5		INS
INS_GS_value	21	5		INS
INS_INFLT_ALGN_lbl	9	1		INS_INFLT_ALGN
INS_LAT_lbl	3	2		INS
INS_LAT_Scratchpad	8	2		INS
INS_LAT_Scratchpad_inv	8	2	i	INS
INS_lbl	3	1		INS
INS_lbl	5	1		INS_INFLT_ALGN
INS_LNG_lbl	3	3		INS
INS_LNG_Scratchpad	8	3		INS
INS_LNG_Scratchpad_inv	8	3	i	INS
INS_MAGV_Scratchpad	10	3		MAGV
INS_MAGV_Scratchpad_inv	10	3	i	MAGV
INS_Ready	16	1		INS
INS_SALT_lbl	2	4		INS
INS_SALT_Scratchpad	9	4		INS
INS_SALT_Scratchpad_inv	9	4	i	INS
INS_SelectedSteerpoint	11	2		FIX
INS_SelectedSteerpoint	21	1		A_CAL_AUTO+A_CAL_MAN+CRUS_TOS+HMCS_ALIGN+HMCS_DISPLAY+HTS_MAN+INS+INS_COMMON+INS_INFLT_ALGN+MAGV+NAV_COMMANDS+NAV_COMMON+NAV_STATUS
INS_SelectedSteerpoint_inv	11	2	i	FIX
INS_STPT_IncDecSymbol	15	2		FIX
INS_STPT_IncDecSymbol	24	1		A_CAL_AUTO+A_CAL_MAN+CRUS_TOS+HMCS_ALIGN+HMCS_DISPLAY+HTS_MAN+INS+INS_COMMON+INS_INFLT_ALGN+MAGV+NAV_COMMANDS+NAV_COMMON+NAV_STATUS
INS_THDG_lbl	2	5		INS
INS_THDG_Scratchpad	8	5		INS
INS_THDG_Scratchpad_inv	8	5	i	INS
INTG Asterisks_lhs	10	5	i	INTG
INTG Asterisks_rhs	16	5	i	INTG
INTG COUPLE Key	21	5		INTG
INTG COUPLE Mode	17	5		INTG
INTG IJAM Key	21	4		INTG
INTG IJAM Mode	16	4		INTG
INTG IJAM Mode_inv	16	4	i	INTG
INTG INTG label	14	1		INTG
INTG INTG Mode	9	1		INTG
INTG M1 Code	5	3		INTG
INTG M1 Decoupled Status	4	3		INTG
INTG M1 Mode	1	3		INTG
INTG M1 Mode_inv	1	3	i	INTG
INTG M2 Code	5	4		INTG
INTG M2 Decoupled Status	4	4		INTG
INTG M2 Mode	1	4		INTG
INTG M2 Mode_inv	1	4	i	INTG
INTG M3 Code	5	5		INTG
INTG M3 Decoupled Status	4	5		INTG
INTG M3 Mode	1	5		INTG
INTG M3 Mode_inv	1	5	i	INTG
INTG M4 Code	21	3		INTG
INTG M4 Decoupled Status	20	3		INTG
INTG M4 Key	22	3		INTG
INTG M4 Mode	17	3		INTG
INTG M4 Mode_inv	17	3	i	INTG
INTG Scratchpad	11	5		INTG
INTG Scratchpad_inv	11	5	i	INTG
INTG TIM Event	21	1		INTG
INTRAFLIGHT lbl	8	1		INTRAFLIGHT
IPF Reset lbl	15	2		NET_STATUS
Keys Msg	4	5		NAV_STATUS
Laser ST Time Asteriscs_lhs	16	5	i	LASER
Laser ST Time Asteriscs_rhs	20	5	i	LASER
Laser ST Time LABEL	2	5		LASER
Laser ST Time VALUE	17	5		LASER
Laser ST Time VALUE_inv	17	5	i	LASER
LASR LABEL	12	1		LASER
LAST lbl	14	5		INTRAFLIGHT
LAST value	19	5		INTRAFLIGHT
LAT	9	2		DEST_DIR
LAT_inv	9	2	i	DEST_DIR
LINK16 lbl	10	1		LINK16
LINK16 STN lbl	8	1		LINK16_STN
List Item 0 Name	20	4		LIST
List Item 0 Number	19	4	i	LIST
List Item 1 Name	2	2		LIST
List Item 1 Number	1	2	i	LIST
List Item 2 Name	8	2		LIST
List Item 2 Number	7	2	i	LIST
List Item 3 Name	14	2		LIST
List Item 3 Number	13	2	i	LIST
List Item 4 Name	2	3		LIST
List Item 4 Number	1	3	i	LIST
List Item 5 Name	8	3		LIST
List Item 5 Number	7	3	i	LIST
List Item 6 Name	14	3		LIST
List Item 6 Number	13	3	i	LIST
List Item 7 Name	2	4		LIST
List Item 7 Number	1	4	i	LIST
List Item 8 Name	8	4		LIST
List Item 8 Number	7	4	i	LIST
List Item 9 Name	14	4		LIST
List Item 9 Number	13	4	i	LIST
List Item E Name	20	3		LIST
List Item E Number	19	3	i	LIST
List Item R Name	20	2		LIST
List Item R Number	19	2	i	LIST
LIST Label	11	1		LIST
LON	9	3		DEST_DIR
LON_inv	9	3	i	DEST_DIR
LST CODE Asteriscs_lhs	13	3	i	LASER
LST CODE Asteriscs_rhs	18	3	i	LASER
LST CODE LABEL	2	3		LASER
LST CODE VALUE	14	3		LASER
LST CODE VALUE_inv	14	3	i	LASER
M1 Code	5	3		IFF_MAIN_STAT+IFF_MAIN_TIM
M1 Lockout Status	4	3		IFF_MAIN_STAT
M1 Mode	2	3		IFF_MAIN_POS+IFF_MAIN_TIM
M1 Mode	1	3		IFF_MAIN_STAT
M1 Mode_inv	2	3	i	IFF_MAIN_POS+IFF_MAIN_TIM
M1 Mode_inv	1	3	i	IFF_MAIN_STAT
M2 Code	5	4		IFF_MAIN_POS+IFF_MAIN_STAT
M2 Lockout Status	4	4		IFF_MAIN_STAT
M2 Mode	2	4		IFF_MAIN_POS+IFF_MAIN_TIM
M2 Mode	1	4		IFF_MAIN_STAT
M2 Mode_inv	2	4	i	IFF_MAIN_POS+IFF_MAIN_TIM
M2 Mode_inv	1	4	i	IFF_MAIN_STAT
M3 Code	5	5		IFF_MAIN_STAT+IFF_MAIN_TIM
M3 Lockout Status	4	5		IFF_MAIN_STAT
M3 Mode	2	5		IFF_MAIN_POS+IFF_MAIN_TIM
M3 Mode	1	5		IFF_MAIN_STAT
M3 Mode_inv	2	5	i	IFF_MAIN_POS+IFF_MAIN_TIM
M3 Mode_inv	1	5	i	IFF_MAIN_STAT
M4 Code	13	3		IFF_MAIN_STAT
M4 Code	14	3		IFF_MAIN_TIM
M4 Key	15	3		IFF_MAIN_STAT+IFF_MAIN_TIM
M4 Mode	10	3		IFF_MAIN_POS+IFF_MAIN_TIM
M4 Mode	9	3		IFF_MAIN_STAT
M4 Mode_inv	10	3	i	IFF_MAIN_POS+IFF_MAIN_TIM
M4 Mode_inv	9	3	i	IFF_MAIN_STAT
M4 Monitoring	10	5		IFF_MAIN_STAT
M4 Monitoring Key	15	5		IFF_MAIN_STAT
MAGV lbl	8	1		MAGV
MAGV Mode	14	1		MAGV
MAN IncDecSymbol	24	1		MAN
MAN Label	11	1		MAN
MAN STPT Num	21	1		MAN
MARK	2	1		MARK
MARK EAST Value	13	5		MARK
MARK EAST Value_inv	13	5	i	MARK
MARK Elevation	2	4		MARK
MARK Elevation Asteriscs_lhs	6	4	i	MARK
MARK Elevation Asteriscs_rhs	15	4	i	MARK
MARK Elevation Value	7	4		MARK
MARK Elevation Value_inv	7	4	i	MARK
MARK GRID DIGIT Value	7	5		MARK
MARK GRID DIGIT Value_inv	7	5	i	MARK
MARK GRID SYMBOL Value	9	5		MARK
MARK GRID SYMBOL Value_inv	9	5	i	MARK
MARK IncDecSymbol	18	1		MARK
MARK Latitude	3	2		MARK
MARK Latitude Asteriscs_lhs	6	2	i	MARK
MARK Latitude Asteriscs_rhs	19	2	i	MARK
MARK Latitude Value	7	2		MARK
MARK Latitude Value_inv	7	2	i	MARK
MARK Longitude	3	3		MARK
MARK Longitude Asteriscs_lhs	6	3	i	MARK
MARK Longitude Asteriscs_rhs	19	3	i	MARK
MARK Longitude Value	7	3		MARK
MARK Longitude Value_inv	7	3	i	MARK
MARK MGRS	2	5		MARK
MARK MGRS Asteriscs_lhs	6	5	i	MARK
MARK MGRS Asteriscs_rhs	24	5	i	MARK
MARK NORTH Value	19	5		MARK
MARK NORTH Value_inv	19	5	i	MARK
MARK Number Asteriscs_lhs	14	1	i	MARK
MARK Number Asteriscs_rhs	19	1	i	MARK
MARK Slash	18	5		MARK
MARK SOURCE	8	1		MARK
MARK SOURCE Asteriscs_lhs	7	1	i	MARK
MARK SOURCE Asteriscs_rhs	12	1	i	MARK
MARK SQUARE Value1	10	5		MARK
MARK SQUARE Value1_inv	10	5	i	MARK
MARK SQUARE Value2	11	5		MARK
MARK SQUARE Value2_inv	11	5	i	MARK
Master_mode	11	1		MODE
Master_mode_ast_lhs	10	1	i	MODE
Master_mode_ast_rhs	14	1	i	MODE
Master_mode_inv	11	1	i	MODE
Master_mode_label	5	1		MODE
MBAL Label	11	3		MAN
MC Code	13	4		IFF_MAIN_STAT
MC Key	15	4		IFF_MAIN_POS+IFF_MAIN_STAT
MC lbl	4	3		LINK16
MC Mode	10	4		IFF_MAIN_POS+IFF_MAIN_STAT+IFF_MAIN_TIM
MC Mode_inv	10	4	i	IFF_MAIN_POS+IFF_MAIN_STAT+IFF_MAIN_TIM
MC value	7	3		LINK16
MC value_inv	7	3	i	LINK16
Misc Item 0 Name	20	4		MISC
Misc Item 0 Number	19	4	i	MISC
Misc Item 1 Name	2	2		MISC
Misc Item 1 Number	1	2	i	MISC
Misc Item 2 Name	8	2		MISC
Misc Item 2 Number	7	2	i	MISC
Misc Item 3 Name	14	2		MISC
Misc Item 3 Number	13	2	i	MISC
Misc Item 4 Name	2	3		MISC
Misc Item 4 Number	1	3	i	MISC
Misc Item 5 Name	8	3		MISC
Misc Item 5 Number	7	3	i	MISC
Misc Item 6 Name	14	3		MISC
Misc Item 6 Number	13	3	i	MISC
Misc Item 7 Name	2	4		MISC
Misc Item 7 Number	1	4	i	MISC
Misc Item 8 Name	8	4		MISC
Misc Item 8 Number	7	4	i	MISC
Misc Item 9 Name	14	4		MISC
Misc Item 9 Number	13	4	i	MISC
Misc Item E Name	20	3		MISC
Misc Item E Number	19	3	i	MISC
Misc Item R Name	20	2		MISC
Misc Item R Number	19	2	i	MISC
MISC Label	11	1		MISC
Mode Asterisks_lhs	19	3	i	IFF_MAIN_POS+IFF_MAIN_TIM
Mode Asterisks_lhs	18	2	i	IFF_MAIN_STAT
Mode Asterisks_rhs	24	3	i	IFF_MAIN_POS+IFF_MAIN_TIM
Mode Asterisks_rhs	24	2	i	IFF_MAIN_STAT
Mode Group State	23	1		IFF_MAIN_POS
Mode label	13	1		IFF_MAIN_STAT
Mode Scratchpad	20	3		IFF_MAIN_POS+IFF_MAIN_TIM
Mode Scratchpad	19	2		IFF_MAIN_STAT
Mode Scratchpad_inv	20	3	i	IFF_MAIN_POS+IFF_MAIN_TIM
Mode Scratchpad_inv	19	2	i	IFF_MAIN_STAT
MS Code	21	5		IFF_MAIN_POS+IFF_MAIN_STAT
MS Key	22	5		IFF_MAIN_POS+IFF_MAIN_STAT
MS Mode	19	5		IFF_MAIN_POS+IFF_MAIN_STAT+IFF_MAIN_TIM
MS Mode_inv	19	5	i	IFF_MAIN_POS+IFF_MAIN_STAT+IFF_MAIN_TIM
MSL FLOOR Asterisks_lhs	15	4	i	ALOW
MSL FLOOR Asterisks_rhs	23	4	i	ALOW
MSL FLOOR label	4	4		ALOW
MSL FLOOR Scratchpad	16	4		ALOW
MSL FLOOR Scratchpad_inv	16	4	i	ALOW
MSN DUR label	4	4		NAV_STATUS
NAV Status lbl	7	1		NAV_COMMANDS
NAV Status lbl	8	1		NAV_STATUS
NAV_FILTER_label	3	2		A_CAL_AUTO
NAV_FILTER_mode	15	2		A_CAL_AUTO
NET STATUS lbl	6	1		NET_STATUS
NTR lbl	6	4		NET_STATUS
NTR status	10	4		NET_STATUS
NUM lbl	21	3		LINK16_STN
OWN lbl	4	3		AG_DL
OWN lbl	15	4		INTRAFLIGHT
OWN lbl	21	2		LINK16_STN
Own num value	23	3		LINK16_STN
Own num value_inv	23	3	i	LINK16_STN
OWN value	8	3		AG_DL
OWN value	19	4		INTRAFLIGHT
P1 lbl	22	5		DEST_UTM_DIR+NET_STATUS
P2 lbl	22	5		LINK16
P2lbl	22	5		DEST_DIR
P3 lbl	22	5		LINK16_STN
P3lbl	22	5		DEST_OA1
P4lbl	22	5		DEST_OA2
P5 lbl	22	5		AG_DL
P6 lbl	22	5		INTRAFLIGHT
POS EVENT - Number	23	4		IFF_MAIN_POS
POS EVENT - Number	23	3		IFF_MAIN_STAT
POS EVENT - OF	21	4		IFF_MAIN_POS
POS EVENT - OF	21	3		IFF_MAIN_STAT
POS EVENT - Side	20	4		IFF_MAIN_POS
POS EVENT - Side	20	3		IFF_MAIN_STAT
Preset Channel Number	8	5		COM_1_GUARD
Preset Frequency	6	5		COM_1+COM_2
Preset Frequency_inv	6	5	i	COM_1+COM_2
Preset Label	3	4		COM_1+COM_2
Preset Number	8	4		COM_1+COM_2
Preset Number_inv	8	4	i	COM_1+COM_2
PRTL lbl	13	4		AG_DL
PRTL status	18	4		AG_DL
Range	6	4		VIP+VRP
Range Asteriscs_lhs	12	4	i	VIP
Range Asteriscs_lhs	10	4	i	VRP
Range Asteriscs_rhs	17	4	i	VIP
Range Asteriscs_rhs	19	4	i	VRP
Range NM	18	4		VIP
Range value	13	4		VIP
Range value	11	4		VRP
Range value_inv	13	4	i	VIP
Range value_inv	11	4	i	VRP
Receiver Mode	14	1		COM_1
Receiver Power Status	14	1		COM_2
RESET GPS label	7	4		NAV_COMMANDS
RESET GPS label_inv	7	4	i	NAV_COMMANDS
RNG	9	3		DEST_OA1+DEST_OA2
RNG Data	12	4		MAN
RNG FT	19	4		MAN
RNG Label	9	4		MAN
RNG_FUEL_REMANING	8	3		CRUS_RNG
RNG_FUEL_REMANING_Value	13	3		CRUS_RNG
RNG_INS_SelectedSteerpoint	13	2		CRUS_RNG
RNG_INS_STPT_IncDecSymbol	17	2		CRUS_RNG
RNG_inv	9	3	i	DEST_OA1+DEST_OA2
RNG_MODE	14	1		CRUS_RNG
RNG_MODE_inv	14	1	i	CRUS_RNG
RNG_STPT_NUM	8	2		CRUS_RNG
RNG_WIND_AT_ALTITUDE	8	5		CRUS_RNG
RNG_WIND_AT_ALTITUDE_Value	14	5		CRUS_RNG
SC lbl	4	4		LINK16
SC value	7	4		LINK16
SC value_inv	7	4	i	LINK16
Scratchpad	15	3		COM_1+COM_2
Scratchpad	13	4		NAV_STATUS
Scratchpad_inv	15	3	i	COM_1+COM_2
Scratchpad_inv	13	4	i	NAV_STATUS
Secure Voice	2	1		COM_1+COM_2
Selected Steerpoint	21	1		ALOW+CMDS_BINGO+CNI+LASER+LINK16+LINK16_STN+LIST+MISC+MODE+NET_STATUS
Selected UHF Frequency	7	1		CNI
Selected VHF Frequency	7	3		CNI
SET label	7	3		BINGO
SQUARE	13	3		DEST_UTM_DIR
SQUARE_inv	13	3	i	DEST_UTM_DIR
SQUARE2	14	3		DEST_UTM_DIR
SQUARE2_inv	14	3	i	DEST_UTM_DIR
STEERPOINT CNVRT Asteriscs_lhs	17	2	i	STPT
STEERPOINT CNVRT Asteriscs_rhs	23	2	i	STPT
STEERPOINT EAST NORTH	1	4		STPT
STEERPOINT EAST NORTH Asteriscs_lhs	12	4	i	STPT
STEERPOINT EAST NORTH Asteriscs_rhs	24	4	i	STPT
STEERPOINT EAST NORTH Value	13	4		STPT
STEERPOINT EAST NORTH Value_inv	13	4	i	STPT
STEERPOINT Elevation	3	4		STPT
STEERPOINT Elevation Asteriscs_lhs	8	4	i	STPT
STEERPOINT Elevation Asteriscs_rhs	17	4	i	STPT
STEERPOINT Elevation Value	9	4		STPT
STEERPOINT Elevation Value_inv	9	4	i	STPT
STEERPOINT ElevationMGRS	7	5		STPT
STEERPOINT ElevationMGRS Asteriscs_lhs	12	5	i	STPT
STEERPOINT ElevationMGRS Asteriscs_rhs	21	5	i	STPT
STEERPOINT ElevationMGRS Value	12	5		STPT
STEERPOINT ElevationMGRS Value_inv	12	5	i	STPT
STEERPOINT GRID	7	2		STPT
STEERPOINT GRID CNVRT	18	2		STPT
STEERPOINT GRID CNVRT_inv	18	2	i	STPT
STEERPOINT GRID DIGIT Asteriscs_lhs	12	2	i	STPT
STEERPOINT GRID DIGIT Asteriscs_rhs	16	2	i	STPT
STEERPOINT GRID DIGIT Value	13	2		STPT
STEERPOINT GRID DIGIT Value_inv	13	2	i	STPT
STEERPOINT GRID SYMBOL Asteriscs_lhs	12	2	i	STPT
STEERPOINT GRID SYMBOL Asteriscs_rhs	16	2	i	STPT
STEERPOINT GRID SYMBOL Value	15	2		STPT
STEERPOINT GRID SYMBOL Value_inv	15	2	i	STPT
STEERPOINT IncDecSymbol	17	1		STPT
STEERPOINT LABEL	7	1		STPT
STEERPOINT Latitude	4	2		STPT
STEERPOINT Latitude Asteriscs_lhs	8	2	i	STPT
STEERPOINT Latitude Asteriscs_rhs	21	2	i	STPT
STEERPOINT Latitude Value	9	2		STPT
STEERPOINT Latitude Value_inv	9	2	i	STPT
STEERPOINT Longitude	4	3		STPT
STEERPOINT Longitude Asteriscs_lhs	8	3	i	STPT
STEERPOINT Longitude Asteriscs_rhs	21	3	i	STPT
STEERPOINT Longitude Value	9	3		STPT
STEERPOINT Longitude Value_inv	9	3	i	STPT
STEERPOINT NUMBER	13	1		STPT
STEERPOINT NUMBER Asteriscs_lhs	12	1	i	STPT
STEERPOINT NUMBER Asteriscs_rhs	16	1	i	STPT
STEERPOINT NUMBER_inv	13	1	i	STPT
STEERPOINT SEQUENCE	19	1		STPT
STEERPOINT SEQUENCE Asteriscs_lhs	18	1	i	STPT
STEERPOINT SEQUENCE Asteriscs_rhs	23	1	i	STPT
STEERPOINT SQUARE	5	3		STPT
STEERPOINT SQUARE Asteriscs_lhs	12	3	i	STPT
STEERPOINT SQUARE Asteriscs_rhs	15	3	i	STPT
STEERPOINT SQUARE Value1	13	3		STPT
STEERPOINT SQUARE Value1_inv	13	3	i	STPT
STEERPOINT SQUARE Value2	14	3		STPT
STEERPOINT SQUARE Value2_inv	14	3	i	STPT
STEERPOINT SQUARE2 Asteriscs_lhs	12	3	i	STPT
STEERPOINT SQUARE2 Asteriscs_rhs	15	3	i	STPT
STEERPOINT Time over current STP	4	5		STPT
STEERPOINT TOS Asteriscs_lhs	8	5	i	STPT
STEERPOINT TOS Asteriscs_rhs	18	5	i	STPT
STEERPOINT TOS Value	9	5		STPT
STEERPOINT TOS Value_inv	9	5	i	STPT
Steerpoint Use	15	1		CNI
STEERPOINT UTM LABEL	3	1		STPT
STN id lbl_1	1	2		LINK16_STN
STN id lbl_2	1	3		LINK16_STN
STN id lbl_3	1	4		LINK16_STN
STN id lbl_4	1	5		LINK16_STN
STN id lbl_5	11	2		LINK16_STN
STN id lbl_6	11	3		LINK16_STN
STN id lbl_7	11	4		LINK16_STN
STN id lbl_8	11	5		LINK16_STN
STN id lbl1	1	2		INTRAFLIGHT
STN id lbl2	1	3		INTRAFLIGHT
STN id lbl3	1	4		INTRAFLIGHT
STN id lbl4	1	5		INTRAFLIGHT
STN id lbl5	11	2		INTRAFLIGHT
STN id lbl6	11	3		INTRAFLIGHT
STN id lbl7	11	4		INTRAFLIGHT
STN id lbl8	11	5		INTRAFLIGHT
STN TDOA value_1	3	2		LINK16_STN
STN TDOA value_2	3	3		LINK16_STN
STN TDOA value_3	3	4		LINK16_STN
STN TDOA value_4	3	5		LINK16_STN
STN TDOA value_5	13	2		LINK16_STN
STN TDOA value_6	13	3		LINK16_STN
STN TDOA value_7	13	4		LINK16_STN
STN TDOA value_8	13	5		LINK16_STN
STN value_1	5	2		LINK16_STN
STN value_1_inv	5	2	i	LINK16_STN
STN value_2	5	3		LINK16_STN
STN value_2_inv	5	3	i	LINK16_STN
STN value_3	5	4		LINK16_STN
STN value_3_inv	5	4	i	LINK16_STN
STN value_4	5	5		LINK16_STN
STN value_4_inv	5	5	i	LINK16_STN
STN value_5	15	2		LINK16_STN
STN value_5_inv	15	2	i	LINK16_STN
STN value_6	15	3		LINK16_STN
STN value_6_inv	15	3	i	LINK16_STN
STN value_7	15	4		LINK16_STN
STN value_7_inv	15	4	i	LINK16_STN
STN value_8	15	5		LINK16_STN
STN value_8_inv	15	5	i	LINK16_STN
STN value1	4	2		INTRAFLIGHT
STN value2	4	3		INTRAFLIGHT
STN value3	4	4		INTRAFLIGHT
STN value4	4	5		INTRAFLIGHT
STN value5	14	2		INTRAFLIGHT
STN value6	14	3		INTRAFLIGHT
STN value7	14	4		INTRAFLIGHT
STN value8	14	5		INTRAFLIGHT
STPT	20	1		MARK
STPT NUMBER	15	1		MARK
STPT NUMBER_inv	15	1	i	MARK
STPT_inv	20	1	i	MARK
SYNC lbl	5	5		NET_STATUS
SYNC status	10	5		NET_STATUS
SYS ACCURACY label	5	4		FIX
SYS ACCURACY label	4	2		NAV_STATUS
SYS ACCURACY value	15	4		FIX
SYS ACCURACY value	15	2		NAV_STATUS
System Time	16	3		CNI
SYSTEM_label	5	2		TIME
SYSTEM_value	14	2		TIME
SYSTEM_value_inv	14	2	i	TIME
T1	15	1		HARM
T1	2	2		HTS_MAN
T1_code	19	1		HARM
T1_code	4	2		HTS_MAN
T1_code_inv	19	1	i	HARM
T1_code_inv	4	2	i	HTS_MAN
T2	15	2		HARM
T2	2	3		HTS_MAN
T2_code	19	2		HARM
T2_code	4	3		HTS_MAN
T2_code_inv	19	2	i	HARM
T2_code_inv	4	3	i	HTS_MAN
T3	15	3		HARM
T3	2	4		HTS_MAN
T3_code	19	3		HARM
T3_code	4	4		HTS_MAN
T3_code_inv	19	3	i	HARM
T3_code_inv	4	4	i	HTS_MAN
T4	15	4		HARM
T4	2	5		HTS_MAN
T4_code	19	4		HARM
T4_code	4	5		HTS_MAN
T4_code_inv	19	4	i	HARM
T4_code_inv	4	5	i	HTS_MAN
T5	15	5		HARM
T5	11	2		HTS_MAN
T5_code	19	5		HARM
T5_code	13	2		HTS_MAN
T5_code_inv	19	5	i	HARM
T5_code_inv	13	2	i	HTS_MAN
T6	11	3		HTS_MAN
T6_code	13	3		HTS_MAN
T6_code_inv	13	3	i	HTS_MAN
T7	11	4		HTS_MAN
T7_code	13	4		HTS_MAN
T7_code_inv	13	4	i	HTS_MAN
T8	11	5		HTS_MAN
T8_code	13	5		HTS_MAN
T8_code_inv	13	5	i	HTS_MAN
TACAN A-A Distance	20	5		CNI
TACAN A-A Distance_inv	20	5	i	CNI
TACAN Band	24	5		CNI
TACAN Channel	21	5		CNI
TACAN Label	20	5		CNI
Target bearing	5	3		VRP
Target bearing Asteriscs_lhs	10	3	i	VRP
Target bearing Asteriscs_rhs	17	3	i	VRP
Target bearing value	11	3		VRP
Target bearing value_inv	11	3	i	VRP
Target number	6	2		VRP
Target number Asteriscs_lhs	10	2	i	VRP
Target number Asteriscs_rhs	14	2	i	VRP
Target number up down arrows	15	2		VRP
Target number value	11	2		VRP
Target number value_inv	11	2	i	VRP
Target to VRP Label	7	1		VRP
Target to VRP Label Asteriscs_lhs	6	1	i	VRP
Target to VRP Label Asteriscs_rhs	17	1	i	VRP
Target to VRP Label_inv	7	1	i	VRP
TblNum	7	1		HARM
TCN BAND Key	7	5		T_ILS_PRIMARY
TCN BAND Label	1	5		T_ILS_PRIMARY
TCN BAND XY	6	5		T_ILS_PRIMARY
TCN BCN ID	5	3		T_ILS_PRIMARY
TCN BCN Label	1	3		T_ILS_PRIMARY
TCN BIG OFF Label	6	1	B	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
TCN CHAN Asterisks_lhs	5	4	i	T_ILS_PRIMARY
TCN CHAN Asterisks_rhs	9	4	i	T_ILS_PRIMARY
TCN CHAN Label	1	4		T_ILS_PRIMARY
TCN CHAN Scratchpad	6	4		T_ILS_PRIMARY
TCN CHAN Scratchpad_inv	6	4	i	T_ILS_PRIMARY
TCN Label	2	1		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
TCN Mode	6	1		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
TGP CODE Asteriscs_lhs	13	2	i	LASER
TGP CODE Asteriscs_rhs	18	2	i	LASER
TGP CODE LABEL	2	2		LASER
TGP CODE VALUE	14	2		LASER
TGP CODE VALUE_inv	14	2	i	LASER
TILS Asterisks_lhs	8	3	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
TILS Asterisks_rhs	15	3	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
TILS Scratchpad	9	3		T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
TILS Scratchpad_inv	9	3	i	T_ILS_BACKUP+T_ILS_COMMON+T_ILS_PRIMARY
TIM EVENT - Time	19	4		IFF_MAIN_STAT
TIME lbl	5	3		NET_STATUS
TIME value	10	3		NET_STATUS
TIME value_inv	10	3	i	NET_STATUS
TIME_label	10	1		TIME
TOD Label	18	4		COM_1
TODO remove label	5	4		CORR_CAMERA+CORR_COMMON_1_5+CORR_COMMON_6_9+CORR_COMMON_ANGLES+CORR_CTVS_1+CORR_CTVS_2+CORR_FCR+CORR_FLIR+CORR_HUD_1+CORR_HUD_2+CORR_INS+CORR_LT_HDPT+CORR_RT_HDPT+DRNG+GPS_INIT_1+GPS_INIT_2+INSM+OFP_1+OFP_2+OFP_COMMON+STPT_BACKUP
TODO remove lbl	5	2		CORR_CAMERA+CORR_COMMON_1_5+CORR_COMMON_6_9+CORR_COMMON_ANGLES+CORR_CTVS_1+CORR_CTVS_2+CORR_FCR+CORR_FLIR+CORR_HUD_1+CORR_HUD_2+CORR_INS+CORR_LT_HDPT+CORR_RT_HDPT+DRNG+GPS_INIT_1+GPS_INIT_2+INSM+OFP_1+OFP_2+OFP_COMMON+STPT_BACKUP
TOF Data	12	5		MAN
TOF Label	9	5		MAN
TOF SEC	18	5		MAN
TOS	9	5		DEST_DIR
TOS_DES_TOS_label	5	3		CRUS_TOS
TOS_DES_TOS_value	13	3		CRUS_TOS
TOS_DES_TOS_value_inv	13	3	i	CRUS_TOS
TOS_ETA_label	9	4		CRUS_TOS
TOS_ETA_value	13	4		CRUS_TOS
TOS_inv	9	5	i	DEST_DIR
TOS_MODE	14	1		CRUS_TOS
TOS_MODE_inv	14	1	i	CRUS_TOS
TOS_REQ_GS_label	5	5		CRUS_TOS
TOS_REQ_GS_value	14	5		CRUS_TOS
TOS_SYSTEM_TIME_label	8	2		CRUS_TOS
TOS_SYSTEM_TIME_value	14	2		CRUS_TOS
TOS_VALID_STPT_value	4	4		CRUS_TOS
TOTAL label	5	4		BINGO
TOTAL LBS label	17	4		BINGO
TOTAL value	12	4		BINGO
UHF IncDecSymbol	6	1		CNI
UHF Mode Rotary	2	1		CNI
UHF Mode Rotary_inv	2	1	i	CNI
UHF Status	2	2		CNI
UTM_DEST	3	1		DEST_UTM_DIR
UTM_DEST_CNVRT	19	2		DEST_UTM_DIR
UTM_DEST_CNVRT_inv	19	2	i	DEST_UTM_DIR
UTM_DEST_EAST/NORTH	1	4		DEST_UTM_DIR
UTM_DEST_ELEV	7	5		DEST_UTM_DIR
UTM_DEST_GRID	7	2		DEST_UTM_DIR
UTM_DEST_SelectedSteerpoint	13	1		DEST_UTM_DIR
UTM_DEST_SelectedSteerpoint_inv	13	1	i	DEST_UTM_DIR
UTM_DEST_SQUARE	5	3		DEST_UTM_DIR
UTM_DEST_STPT_IncDecSymbol	17	1		DEST_UTM_DIR
VCS IncDecSymbol	15	2		LINK16
VHF IncDecSymbol	6	3		CNI
VHF Label	2	3		CNI
VHF Label	9	1		COM_2_GUARD
VHF Label_inv	2	3	i	CNI
VHF Status	2	4		CNI
VIP bearing	5	3		VIP
VIP bearing Asteriscs_lhs	10	3	i	VIP
VIP bearing Asteriscs_rhs	17	3	i	VIP
VIP bearing value	11	3		VIP
VIP bearing value_inv	11	3	i	VIP
VIP number Asteriscs_lhs	10	2	i	VIP
VIP number Asteriscs_rhs	14	2	i	VIP
VIP number up down arrows	15	2		VIP
VIP number value	11	2		VIP
VIP number value_inv	11	2	i	VIP
VIP to TGT Label Asteriscs_lhs	6	1	i	VIP
VIP to TGT Label Asteriscs_rhs	17	1	i	VIP
Visual initial point number	6	2		VIP
Visual initial point to TGT Label	7	1		VIP
Visual initial point to TGT Label_inv	7	1	i	VIP
Wind Magnetic Direction	17	2		CNI
Wind Speed	21	2		CNI
WPT IncDecSymbol	24	1		ALOW+CMDS_BINGO+LASER+LINK16+LINK16_STN+LIST+MISC+MODE+NET_STATUS
WPT IncDecSymbol	20	1		CNI
WSPAN Asteriscs_lhs	13	2	i	MAN
WSPAN Asteriscs_rhs	19	2	i	MAN
WSPAN DATA	14	2		MAN
WSPAN Label	7	2		MAN
XMT lbl	4	2		AG_DL
XMT lbl	12	4		LINK16
XMT status	17	4		LINK16
XMT value	8	2		AG_DL
ZEROIZE GPS label	7	5		NAV_COMMANDS
ZEROIZE GPS label_inv	7	5	i	NAV_COMMANDS]==]

---@type DcsGlassPadCommon|nil
local common = nil

---Parsed layout: name -> array of { x, y, color, pages } candidates.
local dedLayout = nil
---Sorted layout element names for deterministic rendering.
local dedLayoutOrder = nil

---Resolve the directory containing this module file using debug.getinfo().
---@return string|nil dir Directory path ending with a path separator, or nil if unavailable.
local function getModuleDir()
    if not (debug and debug.getinfo) then
        return nil
    end
    -- Wrap debug.getinfo in a Lua closure so level 1 refers to this function, not pcall.
    local ok, info = pcall(function()
        return debug.getinfo(1, "S")
    end)
    if not ok or type(info) ~= "table" or type(info.source) ~= "string" then
        return nil
    end
    local src = info.source
    if src:sub(1, 1) ~= "@" then
        return nil
    end
    return src:sub(2):match("^(.*[/\\])")
end

---Inject the shared helper library provided by the global export runner.
---@param sharedLib DcsGlassPadCommon Shared utility table from lib/common.lua.
local function init(sharedLib)
    if type(sharedLib) == "table" then
        common = sharedLib
    end
end

---Return the shared helper library, loading common.lua lazily for standalone tests.
---Supports both installed DCS layout (../lib/common.lua) and the repo layout
---(../../../lua/lib/common.lua from aircraft/f16c/lua/).
---@return DcsGlassPadCommon|nil lib Shared utility table, or nil when unavailable.
local function ensureCommon()
    if common ~= nil then
        return common
    end
    local modDir = getModuleDir()
    if modDir then
        local sep = modDir:match("[/\\]$") or "\\"
        local candidates = {
            modDir .. ".." .. sep .. "lib" .. sep .. "common.lua",
            modDir .. ".." .. sep .. ".." .. sep .. ".." .. sep .. "lua" .. sep .. "lib" .. sep .. "common.lua",
        }
        for _, candidate in ipairs(candidates) do
            local ok, loaded = pcall(dofile, candidate)
            if ok and type(loaded) == "table" then
                common = loaded
                return common
            end
        end
    end
    local ok, lib = pcall(require, "lib.common")
    if ok and type(lib) == "table" then
        common = lib
    end
    return common
end

---Parse the embedded DED layout table once into a lookup table.
---@return table<string, table[]> layout Parsed layout keyed by element name.
local function loadDedLayout()
    if dedLayout ~= nil then
        return dedLayout
    end
    dedLayout = {}
    for line in DED_LAYOUT_DATA:gmatch("[^\r\n]+") do
        local name, xs, ys, color, pages = line:match("^([^\t]+)\t(%d+)\t(%d+)\t([^\t]*)\t(.*)$")
        if name ~= nil then
            local candidates = dedLayout[name]
            if candidates == nil then
                candidates = {}
                dedLayout[name] = candidates
            end
            local pageList = {}
            if pages ~= "" then
                for page in pages:gmatch("[^+]+") do
                    pageList[#pageList + 1] = page
                end
            end
            candidates[#candidates + 1] = {
                x = tonumber(xs),
                y = tonumber(ys),
                color = color,
                pages = pageList,
            }
        end
    end
    dedLayoutOrder = {}
    for name in pairs(dedLayout) do
        dedLayoutOrder[#dedLayoutOrder + 1] = name
    end
    table.sort(dedLayoutOrder)
    return dedLayout
end

---Return blank 5x24 DED lines and matching format rows.
---@return string[] lines Blank text rows.
---@return string[] fmts Blank format rows (spaces = normal video).
local function blankDed()
    local lines, fmts = {}, {}
    for row = 1, DED_ROWS do
        lines[row] = string.rep(" ", DED_COLS)
        fmts[row] = string.rep(" ", DED_COLS)
    end
    return lines, fmts
end

---DCS F-16 DED font symbol placeholders (see Mods/aircraft/F-16C/Cockpit/Scripts/fonts.lua):
---"a" stacked up/down triangles (increment/decrement symbol), "o" degree ring,
---"u" arrow up, "d" arrow down. Translate to Unicode so the DED can draw the
---proper glyphs instead of showing the raw placeholder letters.
local DED_SYMBOL_MAP = {
    a = "↕",
    o = "°",
    u = "↑",
    d = "↓",
}

---Render raw DED indication text into 5x24 character rows and format rows.
---Mirrors the DCS-BIOS TextDisplay reconstruction: entries whose element name
---exists on the current page are stamped at their layout x/y; single-candidate
---entries always render, ambiguous ones require the guessed page to match.
---@param raw string Raw list_indication(6) output.
---@return string[] lines Five 24-character rows.
---@return string[] fmts Five 24-character format rows ("" normal, "i" inverse, "B" big).
---@return string page Best-effort current DED page name ("" when unknown).
local function renderDed(raw)
    loadDedLayout()
    local lines, fmts = blankDed()
    if type(raw) ~= "string" or raw == "" then
        return lines, fmts, ""
    end
    local lib = ensureCommon()
    if lib == nil then
        return lines, fmts, ""
    end
    local entries = lib.parseIndicationBlocks(raw)
    local ded = {}
    for _, entry in ipairs(entries) do
        if entry.name ~= "" and ded[entry.name] == nil then
            ded[entry.name] = entry.val
        end
    end

    -- Page guess: first visible element that exists on exactly one page.
    local page = ""
    for _, name in ipairs(dedLayoutOrder) do
        if ded[name] ~= nil then
            local candidates = dedLayout[name]
            if #candidates == 1 and #candidates[1].pages == 1 then
                page = candidates[1].pages[1]
                break
            end
        end
    end

    local lineChars, fmtChars = {}, {}
    for row = 1, DED_ROWS do
        lineChars[row] = {}
        fmtChars[row] = {}
        for col = 1, DED_COLS do
            lineChars[row][col] = " "
            fmtChars[row][col] = " "
        end
    end

    for _, name in ipairs(dedLayoutOrder) do
        local value = ded[name]
        if value ~= nil and value ~= "" then
            local candidates = dedLayout[name]
            local chosen = nil
            if #candidates == 1 then
                chosen = candidates[1]
            else
                for _, candidate in ipairs(candidates) do
                    for _, candidatePage in ipairs(candidate.pages) do
                        if candidatePage == page then
                            chosen = candidate
                            break
                        end
                    end
                    if chosen ~= nil then
                        break
                    end
                end
            end
            if chosen ~= nil then
                local row = chosen.y
                if row >= 1 and row <= DED_ROWS then
                    local hasColor = chosen.color ~= nil and chosen.color ~= ""
                    for i = 1, #value do
                        local col = chosen.x + i - 1
                        if col >= 1 and col <= DED_COLS then
                            local ch = value:sub(i, i)
                            if ch ~= " " then
                                lineChars[row][col] = DED_SYMBOL_MAP[ch] or ch
                                if hasColor then
                                    fmtChars[row][col] = chosen.color
                                end
                            elseif hasColor and fmtChars[row][col] == " " then
                                -- A coloured blank tints an as-yet uncoloured cell
                                -- without overwriting characters (DCS-BIOS rule).
                                fmtChars[row][col] = chosen.color
                            end
                        end
                    end
                end
            end
        end
    end

    for row = 1, DED_ROWS do
        lines[row] = table.concat(lineChars[row])
        fmts[row] = table.concat(fmtChars[row])
    end
    return lines, fmts, page
end

---Snap a three-position switch draw argument to -1, 0, or 1.
---@param value number|nil Raw draw argument value.
---@return integer position Snapped position.
local function snapTriState(value)
    if type(value) ~= "number" or value ~= value then
        return 0
    end
    if value > 0.5 then
        return 1
    elseif value < -0.5 then
        return -1
    end
    return 0
end

---Clamp and round a knob draw argument to three decimals in [0, 1].
---@param value number|nil Raw draw argument value.
---@return number knob Normalized knob position.
local function normalizeKnob(value)
    if type(value) ~= "number" or value ~= value then
        return 0
    end
    if value < 0 then
        return 0
    elseif value > 1 then
        return 1
    end
    return math.floor(value * 1000 + 0.5) / 1000
end

---Read ICP switch positions and knob values from DCS draw arguments.
---@return table controls Normalized ICP control state for feedback rendering.
local function readControls()
    local lib = ensureCommon()
    local values = (lib ~= nil) and lib.readArgs(ICP_ARG_IDS, MAIN_DEVICE_ID) or {}
    return {
        drift = snapTriState(values.drift),
        flir_gain = snapTriState(values.flir_gain),
        sym = normalizeKnob(values.sym),
        brt = normalizeKnob(values.brt),
        ret_depr = normalizeKnob(values.ret_depr),
        cont = normalizeKnob(values.cont),
    }
end

---Return true if the DCS aircraft name belongs to the F-16C Viper.
---@param aircraftName string|nil Value of LoGetSelfData().Name.
---@return boolean matched True when this module should handle the aircraft.
local function matches(aircraftName)
    return type(aircraftName) == "string" and string.find(aircraftName, "F%-16") ~= nil
end

---Poll the F-16C DED and ICP and emit a changed (or heartbeat) UDP payload.
---@param ctx table Runner context providing common helpers and sendIfChanged().
---@param now number Current DCS model time in seconds.
---@param selfData table Table returned by LoGetSelfData().
local function poll(ctx, now, selfData)
    local lib = (ctx and ctx.common) or ensureCommon()
    if lib ~= nil then
        common = lib
    end

    local raw = ""
    if type(list_indication) == "function" then
        local ok, indication = pcall(list_indication, DED_INDICATOR)
        if ok and type(indication) == "string" then
            raw = indication
        end
    end

    local lines, fmts, page = renderDed(raw)
    local controls = readControls()
    local digest = table.concat(lines, "|")
        .. "#" .. table.concat(fmts, "|")
        .. "#" .. tostring(page)
        .. "#" .. controls.drift .. "," .. controls.flir_gain
        .. "," .. tostring(controls.sym) .. "," .. tostring(controls.brt)
        .. "," .. tostring(controls.ret_depr) .. "," .. tostring(controls.cont)

    ctx.sendIfChanged("pilot", digest, now, function()
        return {
            v = 1,
            module = MODULE_ID,
            aircraft = (selfData and selfData.Name) or "",
            seat = "pilot",
            t = now,
            ded = {
                page = page,
                lines = lines,
                fmt = fmts,
            },
            controls = controls,
        }
    end)
end

return {
    id = MODULE_ID,
    init = init,
    matches = matches,
    poll = poll,
    -- Exported for offline verification outside DCS.
    DED_COLS = DED_COLS,
    DED_ROWS = DED_ROWS,
    ICP_ARG_IDS = ICP_ARG_IDS,
    DED_INDICATOR = DED_INDICATOR,
    loadDedLayout = loadDedLayout,
    renderDed = renderDed,
    readControls = readControls,
}
